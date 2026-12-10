mod icons;
mod python;
mod win32;

use std::collections::{HashMap, HashSet};
use std::path::{Component, Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::UNIX_EPOCH;

use serde_json::{json, Map, Value};
use tauri::window::Color;
use tauri::{
    AppHandle, Emitter, Manager, RunEvent, State, Theme, WebviewUrl, WebviewWindow,
    WebviewWindowBuilder, WindowEvent,
};
use tauri_plugin_dialog::DialogExt;

use crate::icons::IconCache;
use crate::python::{resolve_app_root, PythonService};

const ALLOWED_ACTIONS: &[&str] = &[
    "scan",
    "options",
    "sources",
    "search",
    "chooseFolder",
    "detail",
    "related",
    "history",
    "historyDetail",
    "listRules",
    "deleteRule",
    "clearRules",
    "review",
    "matrix",
    "pair",
    "preview",
    "execute",
    "edit",
    "cover",
    "openDownloads",
    "beginRename",
    "renameEntry",
    "doubleClickTime",
    "installAiPack",
];

#[derive(Clone)]
struct ReviewFileEntry {
    name: String,
    path: String,
    group: Option<String>,
}

#[derive(Default)]
struct ReviewCache {
    generation: String,
    files: HashMap<String, ReviewFileEntry>,
    folders: HashMap<String, String>,
    types: HashMap<String, ReviewFileEntry>,
}

impl ReviewCache {
    fn clear(&mut self) {
        self.generation.clear();
        self.files.clear();
        self.folders.clear();
        self.types.clear();
    }

    fn remember_folders(&mut self, layout: &[Value]) {
        self.folders.clear();
        for row in layout {
            if row.get("mode").and_then(Value::as_str) != Some("existing") {
                continue;
            }
            let Some(id_key) = value_id_key(row.get("id")) else {
                continue;
            };
            let Some(target) = row.get("target").and_then(Value::as_str) else {
                continue;
            };
            if let Some(group) = self.files.get(&id_key).and_then(|f| f.group.as_ref()) {
                if let Some(parent) = Path::new(target).parent().and_then(Path::to_str) {
                    self.folders.insert(group.clone(), parent.to_string());
                }
            }
        }
    }
}

#[derive(Clone)]
struct SearchRowEntry {
    name: String,
    path: String,
    is_folder: bool,
}

#[derive(Default)]
struct SearchCache {
    revision: u64,
    query: Option<String>,
    rows: HashMap<String, SearchRowEntry>,
}

struct AppState {
    python: Arc<PythonService>,
    icons: Arc<IconCache>,
    allowed: HashSet<&'static str>,
    mutating: AtomicBool,
    review: Mutex<ReviewCache>,
    search: Mutex<SearchCache>,
    theme_source: Mutex<String>,
}

fn value_id_key(value: Option<&Value>) -> Option<String> {
    match value? {
        Value::String(s) => Some(s.clone()),
        Value::Number(n) => Some(n.to_string()),
        _ => None,
    }
}

fn relative_subpath(base: &Path, candidate: &Path) -> Option<PathBuf> {
    let base_parts: Vec<String> = base
        .components()
        .map(|c| component_norm(c))
        .collect();
    let cand_parts: Vec<String> = candidate
        .components()
        .map(|c| component_norm(c))
        .collect();
    if cand_parts.len() < base_parts.len() {
        return None;
    }
    for (a, b) in base_parts.iter().zip(cand_parts.iter()) {
        if a != b {
            return None;
        }
    }
    let mut rel = PathBuf::new();
    for comp in candidate.components().skip(base_parts.len()) {
        rel.push(comp.as_os_str());
    }
    Some(rel)
}

fn component_norm(c: Component<'_>) -> String {
    c.as_os_str().to_string_lossy().to_ascii_lowercase()
}

fn sync_window_theme(window: &WebviewWindow, dark: bool) -> &'static str {
    let bg = if dark {
        Color(0x0F, 0x0F, 0x15, 0xFF)
    } else {
        Color(0xF8, 0xF8, 0xFB, 0xFF)
    };
    let _ = window.set_background_color(Some(bg));
    #[cfg(windows)]
    if let Ok(hwnd) = window.hwnd() {
        win32::apply_titlebar_theme(hwnd.0, dark);
    }
    let effective = if dark { "dark" } else { "light" };
    let _ = window.emit("theme-changed", effective);
    effective
}

async fn pick_folder(app: &AppHandle, window: &WebviewWindow, title: &str) -> Option<String> {
    let (tx, rx) = tokio::sync::oneshot::channel();
    app.dialog()
        .file()
        .set_title(title)
        .set_parent(window)
        .pick_folder(move |folder| {
            let path = folder.and_then(|fp| fp.into_path().ok()).map(|p| p.to_string_lossy().into_owned());
            let _ = tx.send(path);
        });
    rx.await.ok().flatten()
}

struct MutatingGuard<'a>(&'a AtomicBool);
impl Drop for MutatingGuard<'_> {
    fn drop(&mut self) {
        self.0.store(false, Ordering::SeqCst);
    }
}

#[tauri::command]
async fn desktop_call(
    app: AppHandle,
    window: WebviewWindow,
    state: State<'_, AppState>,
    action: String,
    args: Option<Value>,
) -> Result<Value, String> {
    let mut args_obj: Map<String, Value> = match args {
        Some(Value::Object(m)) => m,
        _ => Map::new(),
    };

    if action == "searchModified" {
        let id = value_id_key(args_obj.get("id")).unwrap_or_default();
        let target_path = state
            .search
            .lock()
            .ok()
            .and_then(|s| s.rows.get(&id).map(|r| r.path.clone()));
        let Some(path) = target_path else {
            return Ok(json!({ "ok": true, "value": Value::Null }));
        };
        let mtime = tokio::fs::metadata(path)
            .await
            .ok()
            .and_then(|m| m.modified().ok())
            .and_then(|t| t.duration_since(UNIX_EPOCH).ok())
            .map(|d| d.as_secs_f64() * 1000.0);
        return Ok(json!({ "ok": true, "value": mtime }));
    }

    if action == "openReviewEntry" {
        let entry = args_obj.get("entry").and_then(Value::as_str).unwrap_or("");
        let id = value_id_key(args_obj.get("id")).unwrap_or_default();
        let gen = args_obj
            .get("generation")
            .and_then(Value::as_str)
            .unwrap_or("");
        let source = state.review.lock().ok().and_then(|r| {
            if r.generation != gen {
                return None;
            }
            if entry == "file" {
                r.files.get(&id).map(|f| f.path.clone())
            } else {
                r.folders.get(&id).cloned()
            }
        });
        let Some(source) = source else {
            return Ok(json!({ "ok": false, "error": "목록에서 다시 선택하세요." }));
        };
        return match win32::open_path_shell(&source) {
            Ok(()) => Ok(json!({ "ok": true, "value": true })),
            Err(error) => Ok(json!({ "ok": false, "error": error })),
        };
    }

    if action == "beginRename" && args_obj.get("entry").and_then(Value::as_str) == Some("search") {
        let id = value_id_key(args_obj.get("id")).unwrap_or_default();
        let path = state
            .search
            .lock()
            .ok()
            .and_then(|s| s.rows.get(&id).map(|r| r.path.clone()));
        let Some(source) = path else {
            return Ok(json!({ "ok": false, "error": "검색 결과에서 다시 선택하세요." }));
        };
        args_obj.clear();
        args_obj.insert("entry".to_string(), json!("search"));
        args_obj.insert("source".to_string(), json!(source));
    }

    if action == "reviewIcons" {
        let gen = args_obj
            .get("generation")
            .and_then(Value::as_str)
            .unwrap_or("")
            .to_string();
        let snapshot: Vec<(String, ReviewFileEntry)> = match state.review.lock() {
            Ok(r) if r.generation == gen => r
                .types
                .iter()
                .map(|(ext, row)| (ext.clone(), row.clone()))
                .collect(),
            _ => return Ok(json!({ "ok": true, "value": {} })),
        };
        let cache = Arc::clone(&state.icons);
        let icons_map = tokio::task::spawn_blocking(move || {
            let mut out = Map::new();
            for (ext, row) in snapshot {
                let data_url = cache.get_or_extract(&row.name, &row.path);
                out.insert(ext, Value::String(data_url));
            }
            out
        })
        .await
        .unwrap_or_default();
        let still_current = state
            .review
            .lock()
            .map(|r| r.generation == gen)
            .unwrap_or(false);
        return Ok(json!({
            "ok": true,
            "value": if still_current { Value::Object(icons_map) } else { json!({}) }
        }));
    }

    if action == "openSearchResult" {
        let id = value_id_key(args_obj.get("id")).unwrap_or_default();
        let target = state
            .search
            .lock()
            .ok()
            .and_then(|s| s.rows.get(&id).map(|r| r.path.clone()));
        let Some(target) = target.filter(|p| Path::new(p).is_absolute()) else {
            return Ok(json!({
                "ok": false,
                "error": "검색 결과가 바뀌었습니다. 이름을 다시 선택하세요."
            }));
        };
        return match win32::open_path_shell(&target) {
            Ok(()) => Ok(json!({ "ok": true, "value": true })),
            Err(error) => Ok(json!({
                "ok": false,
                "error": format!("열 수 없습니다. 파일 위치와 기본 앱을 확인하세요. {error}")
            })),
        };
    }

    if action == "searchIcons" {
        let (revision, snapshot): (u64, Vec<(String, SearchRowEntry)>) = match state.search.lock() {
            Ok(s) => (
                s.revision,
                s.rows
                    .iter()
                    .filter(|(_, row)| !row.is_folder)
                    .map(|(id, row)| (id.clone(), row.clone()))
                    .collect(),
            ),
            Err(_) => return Ok(json!({ "ok": true, "value": {} })),
        };
        let cache = Arc::clone(&state.icons);
        let icons_map = tokio::task::spawn_blocking(move || {
            let mut out = Map::new();
            for (id, row) in snapshot {
                let data_url = cache.get_or_extract(&row.name, &row.path);
                out.insert(id, Value::String(data_url));
            }
            out
        })
        .await
        .unwrap_or_default();
        let still_current = state
            .search
            .lock()
            .map(|s| s.revision == revision)
            .unwrap_or(false);
        return Ok(json!({
            "ok": true,
            "value": if still_current { Value::Object(icons_map) } else { json!({}) }
        }));
    }

    if !state.allowed.contains(action.as_str()) {
        return Ok(json!({ "ok": false, "error": "지원하지 않는 작업입니다." }));
    }

    let writes = action == "execute" || action == "renameEntry";
    let _guard = if writes {
        if state.mutating.swap(true, Ordering::SeqCst) {
            return Ok(json!({ "ok": false, "error": "파일을 처리하고 있습니다." }));
        }
        Some(MutatingGuard(&state.mutating))
    } else {
        None
    };

    if action == "chooseFolder" {
        let selected = pick_folder(&app, &window, "폴더 선택").await;
        return Ok(json!({ "ok": true, "value": selected }));
    }

    if action == "preview" && args_obj.get("kind").and_then(Value::as_str) == Some("manual") {
        let selected = pick_folder(&app, &window, "파일을 이동할 기존 폴더").await;
        let Some(destination) = selected else {
            return Ok(json!({ "ok": true, "value": Value::Null }));
        };
        args_obj.insert("destination".to_string(), Value::String(destination));
    }

    let search_revision = if action == "search" {
        let query = args_obj
            .get("query")
            .and_then(Value::as_str)
            .map(ToString::to_string);
        if let Ok(mut s) = state.search.lock() {
            s.revision += 1;
            if s.query != query {
                s.rows.clear();
                s.query = query;
            }
            Some(s.revision)
        } else {
            None
        }
    } else {
        None
    };

    let mut reply = state.python.call(&action, Value::Object(args_obj)).await;
    let ok = reply.get("ok").and_then(Value::as_bool).unwrap_or(false);

    if action == "scan" && ok {
        if let (Some(val), Ok(mut review)) = (reply.get("value"), state.review.lock()) {
            review.clear();
            review.generation = val
                .get("generation")
                .and_then(Value::as_str)
                .unwrap_or("")
                .to_string();
            if let Some(files) = val.get("files").and_then(Value::as_array) {
                for f in files {
                    let Some(id_key) = value_id_key(f.get("id")) else {
                        continue;
                    };
                    let entry = ReviewFileEntry {
                        name: f
                            .get("name")
                            .and_then(Value::as_str)
                            .unwrap_or("")
                            .to_string(),
                        path: f
                            .get("path")
                            .and_then(Value::as_str)
                            .unwrap_or("")
                            .to_string(),
                        group: f
                            .get("group")
                            .and_then(Value::as_str)
                            .map(ToString::to_string),
                    };
                    if let Some(ext) = f.get("ext").and_then(Value::as_str) {
                        review
                            .types
                            .entry(ext.to_string())
                            .or_insert_with(|| entry.clone());
                    }
                    review.files.insert(id_key, entry);
                }
            }
            if let Some(layout) = val.get("layout").and_then(Value::as_array) {
                review.remember_folders(layout);
            }
        }
    }

    if action == "execute" && ok {
        let r = reply.get("value");
        let changed = match r {
            None | Some(Value::Null) | Some(Value::Array(_)) => true,
            Some(obj) => {
                let cancelled = obj
                    .get("cancelled")
                    .and_then(Value::as_bool)
                    .unwrap_or(false);
                if !cancelled {
                    true
                } else {
                    let summary = obj.get("summary");
                    let moved = summary
                        .and_then(|s| s.get("moved"))
                        .and_then(Value::as_u64)
                        .unwrap_or(0);
                    let trashed = summary
                        .and_then(|s| s.get("trashed"))
                        .and_then(Value::as_u64)
                        .unwrap_or(0);
                    let deleted = summary
                        .and_then(|s| s.get("deleted"))
                        .and_then(Value::as_u64)
                        .unwrap_or(0);
                    let rollback_failed = summary
                        .and_then(|s| s.get("rollbackFailed"))
                        .and_then(Value::as_u64)
                        .unwrap_or(0);
                    (moved + trashed + deleted + rollback_failed) > 0
                }
            }
        };
        if changed {
            if let Ok(mut review) = state.review.lock() {
                review.clear();
            }
        }
    }

    if action == "renameEntry" && ok {
        if let Some(val) = reply.get("value") {
            let old = val.get("old").and_then(Value::as_str).unwrap_or("");
            let next = val.get("path").and_then(Value::as_str).unwrap_or("");
            if !old.is_empty() && !next.is_empty() {
                let old_path = Path::new(old);
                let next_path = Path::new(next);
                let next_name = next_path
                    .file_name()
                    .and_then(|n| n.to_str())
                    .unwrap_or("")
                    .to_string();
                if let Ok(mut s) = state.search.lock() {
                    for row in s.rows.values_mut() {
                        if let Some(rel) = relative_subpath(old_path, Path::new(&row.path)) {
                            if rel.as_os_str().is_empty() {
                                row.name = next_name.clone();
                                row.path = next.to_string();
                            } else {
                                row.path = next_path.join(rel).to_string_lossy().into_owned();
                            }
                        }
                    }
                }
            }
            if let Ok(mut review) = state.review.lock() {
                if let Some(layout) = val.get("layout").and_then(Value::as_array) {
                    review.remember_folders(layout);
                }
                if val.get("refresh").and_then(Value::as_bool).unwrap_or(false) {
                    review.generation.clear();
                }
            }
        }
    }

    if action == "search" && ok {
        if let (Some(rev), Ok(mut s)) = (search_revision, state.search.lock()) {
            if rev == s.revision {
                let previous_ids: HashMap<String, String> = s
                    .rows
                    .iter()
                    .map(|(id, row)| (row.path.clone(), id.clone()))
                    .collect();
                s.rows.clear();
                if let Some(results) = reply
                    .get_mut("value")
                    .and_then(|v| v.get_mut("results"))
                    .and_then(Value::as_array_mut)
                {
                    for (i, row) in results.iter_mut().enumerate() {
                        let path = row
                            .get("path")
                            .and_then(Value::as_str)
                            .unwrap_or("")
                            .to_string();
                        let name = row
                            .get("name")
                            .and_then(Value::as_str)
                            .unwrap_or("")
                            .to_string();
                        let is_folder = row
                            .get("isFolder")
                            .and_then(Value::as_bool)
                            .unwrap_or(false);
                        let id = previous_ids
                            .get(&path)
                            .cloned()
                            .unwrap_or_else(|| format!("{rev}-{i}"));
                        if let Some(obj) = row.as_object_mut() {
                            obj.insert("id".to_string(), Value::String(id.clone()));
                        }
                        s.rows.insert(
                            id,
                            SearchRowEntry {
                                name,
                                path,
                                is_folder,
                            },
                        );
                    }
                }
            }
        }
    }

    Ok(reply)
}

#[tauri::command]
fn desktop_cancel(state: State<'_, AppState>, task_id: Option<String>) {
    state.python.send_fire_and_forget(json!({
        "action": "cancel",
        "taskId": task_id.unwrap_or_default()
    }));
}

#[tauri::command]
fn desktop_cancel_search(state: State<'_, AppState>) {
    if let Ok(mut s) = state.search.lock() {
        s.revision += 1;
        s.rows.clear();
    }
    state
        .python
        .send_fire_and_forget(json!({ "action": "cancelSearch" }));
}

#[tauri::command]
fn desktop_appearance(
    window: WebviewWindow,
    state: State<'_, AppState>,
    theme: String,
    size: String,
) -> Option<String> {
    let zoom = match size.as_str() {
        "small" => 1.0,
        "medium" => 1.12,
        "large" => 1.25,
        _ => return None,
    };
    let tauri_theme = match theme.as_str() {
        "system" => None,
        "light" => Some(Theme::Light),
        "dark" => Some(Theme::Dark),
        _ => return None,
    };
    if let Ok(mut src) = state.theme_source.lock() {
        *src = theme.clone();
    }
    let _ = window.set_theme(tauri_theme);
    let _ = window.set_zoom(zoom);
    let effective_dark = match tauri_theme {
        Some(Theme::Dark) => true,
        Some(Theme::Light) => false,
        None | Some(_) => matches!(window.theme().ok(), Some(Theme::Dark)),
    };
    let effective = sync_window_theme(&window, effective_dark);
    Some(effective.to_string())
}

#[tauri::command]
fn desktop_ready(window: WebviewWindow) {
    let _ = window.show();
}

fn parse_cli_flag(prefix: &str) -> Option<String> {
    let args: Vec<String> = std::env::args().skip(1).collect();
    for (idx, arg) in args.iter().enumerate() {
        if let Some(val) = arg.strip_prefix(prefix) {
            if let Some(rest) = val.strip_prefix('=') {
                return Some(rest.to_string());
            }
            if val.is_empty() {
                return args.get(idx + 1).cloned();
            }
        }
    }
    None
}

pub fn run() {
    win32::set_app_user_model_id("DownloadsOrganizer.Filo");

    let custom_profile = parse_cli_flag("--user-data-dir");
    let debug_port = parse_cli_flag("--remote-debugging-port");
    let debug_addr = parse_cli_flag("--remote-debugging-address");

    let builder = tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
            if let Some(win) = app.get_webview_window("main") {
                let _ = win.unminimize();
                let _ = win.show();
                let _ = win.set_focus();
            }
        }))
        .invoke_handler(tauri::generate_handler![
            desktop_call,
            desktop_cancel,
            desktop_cancel_search,
            desktop_appearance,
            desktop_ready,
        ])
        .setup(move |app| {
            let root = resolve_app_root();
            let python = PythonService::new(app.handle().clone(), root);
            // Warm up Python service asynchronously so the window opens immediately.
            let _ = python.ensure_started();

            let state = AppState {
                python,
                icons: Arc::new(IconCache::default()),
                allowed: ALLOWED_ACTIONS.iter().copied().collect(),
                mutating: AtomicBool::new(false),
                review: Mutex::new(ReviewCache::default()),
                search: Mutex::new(SearchCache::default()),
                theme_source: Mutex::new("system".to_string()),
            };
            app.manage(state);

            let mut win_builder = WebviewWindowBuilder::new(
                app,
                "main",
                WebviewUrl::App("index.html".into()),
            )
            .title("Filo")
            .inner_size(1380.0, 920.0)
            .min_inner_size(870.0, 630.0)
            .visible(false)
            .resizable(true)
            .decorations(true)
            .on_navigation(|url| {
                let host = url.host_str().unwrap_or("");
                matches!(url.scheme(), "tauri" | "about")
                    || (url.scheme() == "http" && host == "tauri.localhost")
                    || (url.scheme() == "https" && host == "tauri.localhost")
            });

            if let Some(profile) = custom_profile {
                win_builder = win_builder.data_directory(PathBuf::from(profile));
            }

            if let Some(port) = debug_port {
                let mut extra = format!("--remote-debugging-port={port}");
                if let Some(addr) = debug_addr {
                    extra.push_str(&format!(" --remote-debugging-address={addr}"));
                }
                win_builder = win_builder.additional_browser_args(&extra);
            }

            let window = win_builder.build()?;

            let initial_dark = matches!(window.theme().ok(), Some(Theme::Dark));
            let _ = sync_window_theme(&window, initial_dark);

            // Safety fallback: show window even if frontend script fails to call desktop_ready.
            let fallback_win = window.clone();
            tauri::async_runtime::spawn(async move {
                tokio::time::sleep(std::time::Duration::from_millis(900)).await;
                let _ = fallback_win.show();
            });

            Ok(())
        })
        .on_window_event(|window, event| match event {
            WindowEvent::CloseRequested { api, .. } => {
                let state = window.state::<AppState>();
                if state.mutating.load(Ordering::SeqCst) {
                    api.prevent_close();
                    let _ = window.emit(
                        "scan-status",
                        json!({ "toast": "파일 처리를 마친 뒤 창을 닫을 수 있어요." }),
                    );
                }
            }
            WindowEvent::ThemeChanged(theme) => {
                let state = window.state::<AppState>();
                let follow_system = state
                    .theme_source
                    .lock()
                    .map(|s| s.as_str() == "system")
                    .unwrap_or(true);
                if follow_system {
                    if let Some(wv) = window.app_handle().get_webview_window(window.label()) {
                        let _ = sync_window_theme(&wv, matches!(theme, Theme::Dark));
                    }
                }
            }
            _ => {}
        });

    let app = match builder.build(tauri::generate_context!()) {
        Ok(app) => app,
        Err(err) => {
            win32::show_fatal_error(
                "Filo 실행 오류",
                &format!(
                    "Filo 화면(WebView2)을 초기화할 수 없습니다.\n\n\
                     Windows 10 환경에서는 Microsoft Edge WebView2 런타임 설치가 필요할 수 있습니다.\n\
                     공식 다운로드: https://go.microsoft.com/fwlink/p/?LinkId=2124703\n\n\
                     오류 내용: {err}"
                ),
            );
            return;
        }
    };

    app.run(|app_handle, event| {
        if let RunEvent::Exit = event {
            let state = app_handle.state::<AppState>();
            if !state.mutating.load(Ordering::SeqCst) {
                state.python.shutdown();
            }
        }
    });
}
