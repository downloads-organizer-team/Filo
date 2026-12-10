use std::collections::HashMap;
use std::io::{BufRead, BufReader, Read, Write};
use std::path::{Path, PathBuf};
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex};
use std::thread;

use serde_json::{json, Value};
use tauri::{AppHandle, Emitter};
use tokio::sync::oneshot;

#[cfg(windows)]
use std::os::windows::process::CommandExt;

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

pub fn resolve_app_root() -> PathBuf {
    if let Ok(explicit) = std::env::var("FILO_ROOT") {
        let p = PathBuf::from(explicit);
        if p.join("organizer").join("desktop_service.py").is_file() {
            return p;
        }
    }
    if let Ok(exe) = std::env::current_exe() {
        let mut cursor = exe.parent().map(Path::to_path_buf);
        for _ in 0..6 {
            if let Some(dir) = cursor {
                if dir.join("organizer").join("desktop_service.py").is_file() {
                    return dir;
                }
                cursor = dir.parent().map(Path::to_path_buf);
            } else {
                break;
            }
        }
    }
    std::env::current_dir().unwrap_or_else(|_| PathBuf::from("."))
}

struct RunningChild {
    generation: u64,
    stdin: ChildStdin,
    _child: Child,
}

pub struct PythonService {
    app: AppHandle,
    root: PathBuf,
    sequence: AtomicU64,
    child_gen: AtomicU64,
    child: Mutex<Option<RunningChild>>,
    pending: Arc<Mutex<HashMap<u64, oneshot::Sender<Value>>>>,
}

impl PythonService {
    pub fn new(app: AppHandle, root: PathBuf) -> Arc<Self> {
        Arc::new(Self {
            app,
            root,
            sequence: AtomicU64::new(0),
            child_gen: AtomicU64::new(0),
            child: Mutex::new(None),
            pending: Arc::new(Mutex::new(HashMap::new())),
        })
    }

    pub fn ensure_started(self: &Arc<Self>) -> Result<(), String> {
        let mut guard = self
            .child
            .lock()
            .map_err(|_| "Python 서비스 상태 잠금에 실패했습니다.".to_string())?;
        if guard.is_some() {
            return Ok(());
        }
        let running = self.spawn_locked()?;
        *guard = Some(running);
        Ok(())
    }

    fn spawn_locked(self: &Arc<Self>) -> Result<RunningChild, String> {
        let packaged = self.root.join("python").join("python.exe");
        let python_bin: PathBuf = if packaged.is_file() {
            packaged
        } else if let Ok(custom) = std::env::var("FILO_PYTHON") {
            PathBuf::from(custom)
        } else {
            PathBuf::from("python.exe")
        };

        let mut cmd = Command::new(&python_bin);
        cmd.args(["-B", "-X", "utf8", "-u", "-m", "organizer.desktop_service"])
            .current_dir(&self.root)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped());

        #[cfg(windows)]
        cmd.creation_flags(CREATE_NO_WINDOW);

        let mut proc = cmd.spawn().map_err(|e| {
            format!(
                "분석 엔진(Python)을 시작할 수 없습니다 ({}): {e}",
                python_bin.display()
            )
        })?;

        let stdin = proc
            .stdin
            .take()
            .ok_or_else(|| "Python 표준 입력 파이프를 열 수 없습니다.".to_string())?;
        let stdout = proc
            .stdout
            .take()
            .ok_or_else(|| "Python 표준 출력 파이프를 열 수 없습니다.".to_string())?;
        let stderr = proc
            .stderr
            .take()
            .ok_or_else(|| "Python 표준 오류 파이프를 열 수 없습니다.".to_string())?;

        let gen = self.child_gen.fetch_add(1, Ordering::SeqCst) + 1;
        let error_tail = Arc::new(Mutex::new(String::new()));

        // Stderr reader thread
        {
            let error_tail = Arc::clone(&error_tail);
            thread::spawn(move || {
                let mut reader = BufReader::new(stderr);
                let mut buf = [0u8; 1024];
                loop {
                    match reader.read(&mut buf) {
                        Ok(0) | Err(_) => break,
                        Ok(n) => {
                            let chunk = String::from_utf8_lossy(&buf[..n]);
                            if let Ok(mut tail) = error_tail.lock() {
                                tail.push_str(&chunk);
                                if tail.len() > 1200 {
                                    let keep_from = tail.len() - 1200;
                                    let mut idx = keep_from;
                                    while idx < tail.len() && !tail.is_char_boundary(idx) {
                                        idx += 1;
                                    }
                                    tail.drain(..idx);
                                }
                            }
                        }
                    }
                }
            });
        }

        // Stdout reader thread
        {
            let svc = Arc::clone(self);
            let error_tail = Arc::clone(&error_tail);
            thread::spawn(move || {
                let reader = BufReader::new(stdout);
                for line in reader.lines() {
                    let Ok(line) = line else { break };
                    let Ok(response) = serde_json::from_str::<Value>(&line) else {
                        continue;
                    };
                    if let Some(status) = response.get("status") {
                        let _ = svc.app.emit("scan-status", status);
                        continue;
                    }
                    if let Some(id) = response.get("id").and_then(Value::as_u64) {
                        if let Ok(mut pending) = svc.pending.lock() {
                            if let Some(tx) = pending.remove(&id) {
                                let _ = tx.send(response);
                            }
                        }
                    }
                }

                let err_msg = error_tail
                    .lock()
                    .ok()
                    .map(|s| s.trim().to_string())
                    .filter(|s| !s.is_empty())
                    .unwrap_or_else(|| "분석 엔진이 종료되었습니다. 다시 분석하세요.".to_string());
                svc.handle_ended(gen, err_msg);
            });
        }

        Ok(RunningChild {
            generation: gen,
            stdin,
            _child: proc,
        })
    }

    fn handle_ended(&self, gen: u64, message: String) {
        if let Ok(mut guard) = self.child.lock() {
            if guard.as_ref().is_some_and(|c| c.generation == gen) {
                *guard = None;
            } else {
                return;
            }
        }
        if let Ok(mut pending) = self.pending.lock() {
            for (_, tx) in pending.drain() {
                let _ = tx.send(json!({ "ok": false, "error": message }));
            }
        }
    }

    pub async fn call(self: &Arc<Self>, action: &str, args: Value) -> Value {
        let id = self.sequence.fetch_add(1, Ordering::SeqCst) + 1;
        let (tx, rx) = oneshot::channel();
        {
            let Ok(mut pending) = self.pending.lock() else {
                return json!({ "ok": false, "error": "요청 대기열에 접근할 수 없습니다." });
            };
            pending.insert(id, tx);
        }

        let payload = json!({ "id": id, "action": action, "args": args });
        if let Err(err) = self.write_line(&payload) {
            if let Ok(mut pending) = self.pending.lock() {
                pending.remove(&id);
            }
            return json!({ "ok": false, "error": err });
        }

        rx.await
            .unwrap_or_else(|_| json!({ "ok": false, "error": "분석 엔진 응답이 중단되었습니다." }))
    }

    pub fn send_fire_and_forget(self: &Arc<Self>, payload: Value) {
        if let Ok(mut guard) = self.child.lock() {
            if let Some(ref mut running) = *guard {
                if let Ok(mut line) = serde_json::to_string(&payload) {
                    line.push('\n');
                    let _ = running.stdin.write_all(line.as_bytes());
                    let _ = running.stdin.flush();
                }
            }
        }
    }

    fn write_line(self: &Arc<Self>, payload: &Value) -> Result<(), String> {
        let mut line = serde_json::to_string(payload).map_err(|e| e.to_string())?;
        line.push('\n');

        let mut guard = self
            .child
            .lock()
            .map_err(|_| "Python 서비스 상태 잠금에 실패했습니다.".to_string())?;
        if guard.is_none() {
            *guard = Some(self.spawn_locked()?);
        }
        if let Some(ref mut running) = *guard {
            if let Err(err) = running
                .stdin
                .write_all(line.as_bytes())
                .and_then(|_| running.stdin.flush())
            {
                let gen = running.generation;
                drop(guard);
                self.handle_ended(gen, err.to_string());
                return Err(err.to_string());
            }
        }
        Ok(())
    }

    pub fn shutdown(&self) {
        if let Ok(mut guard) = self.child.lock() {
            // Dropping RunningChild closes stdin so desktop_service.py exits cleanly.
            let _ = guard.take();
        }
    }
}
