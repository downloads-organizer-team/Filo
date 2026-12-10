#[cfg(windows)]
mod imp {
    use std::ffi::c_void;
    use std::iter::once;
    use std::os::windows::ffi::OsStrExt;
    use std::path::Path;
    use std::ptr;

    use windows_sys::Win32::Graphics::Dwm::DwmSetWindowAttribute;
    use windows_sys::Win32::UI::Shell::{
        SetCurrentProcessExplicitAppUserModelID, ShellExecuteW,
    };
    use windows_sys::Win32::UI::WindowsAndMessaging::{
        MessageBoxW, MB_ICONERROR, MB_OK, SW_SHOWNORMAL,
    };

    const DWMWA_USE_IMMERSIVE_DARK_MODE_BEFORE_20H1: u32 = 19;
    const DWMWA_USE_IMMERSIVE_DARK_MODE: u32 = 20;
    const DWMWA_CAPTION_COLOR: u32 = 35;
    const DWMWA_TEXT_COLOR: u32 = 36;

    pub fn to_wide(text: &str) -> Vec<u16> {
        std::ffi::OsStr::new(text).encode_wide().chain(once(0)).collect()
    }

    pub fn set_app_user_model_id(id: &str) {
        let wide = to_wide(id);
        unsafe {
            let _ = SetCurrentProcessExplicitAppUserModelID(wide.as_ptr());
        }
    }

    pub fn apply_titlebar_theme(hwnd_raw: *mut c_void, dark: bool) {
        if hwnd_raw.is_null() {
            return;
        }
        let use_dark: i32 = if dark { 1 } else { 0 };
        // COLORREF is 0x00BBGGRR:
        // Dark  bg #0F0F15 -> 0x00150F0F, text #F2F1FA -> 0x00FAF1F2
        // Light bg #F8F8FB -> 0x00FBF8F8, text #1F1E2E -> 0x002E1E1F
        let caption_color: u32 = if dark { 0x00150F0F } else { 0x00FBF8F8 };
        let text_color: u32 = if dark { 0x00FAF1F2 } else { 0x002E1E1F };
        unsafe {
            let hr = DwmSetWindowAttribute(
                hwnd_raw,
                DWMWA_USE_IMMERSIVE_DARK_MODE,
                (&use_dark as *const i32).cast::<c_void>(),
                std::mem::size_of::<i32>() as u32,
            );
            if hr != 0 {
                let _ = DwmSetWindowAttribute(
                    hwnd_raw,
                    DWMWA_USE_IMMERSIVE_DARK_MODE_BEFORE_20H1,
                    (&use_dark as *const i32).cast::<c_void>(),
                    std::mem::size_of::<i32>() as u32,
                );
            }
            let _ = DwmSetWindowAttribute(
                hwnd_raw,
                DWMWA_CAPTION_COLOR,
                (&caption_color as *const u32).cast::<c_void>(),
                std::mem::size_of::<u32>() as u32,
            );
            let _ = DwmSetWindowAttribute(
                hwnd_raw,
                DWMWA_TEXT_COLOR,
                (&text_color as *const u32).cast::<c_void>(),
                std::mem::size_of::<u32>() as u32,
            );
        }
    }

    pub fn open_path_shell(path: &str) -> Result<(), String> {
        if !Path::new(path).exists() {
            return Err("대상 파일이나 폴더를 찾을 수 없습니다.".to_string());
        }
        let op = to_wide("open");
        let target = to_wide(path);
        let result = unsafe {
            ShellExecuteW(
                ptr::null_mut(),
                op.as_ptr(),
                target.as_ptr(),
                ptr::null(),
                ptr::null(),
                SW_SHOWNORMAL,
            )
        };
        let code = result as isize;
        if code > 32 {
            Ok(())
        } else {
            Err(format!("Windows Shell 오류 코드 ({code})"))
        }
    }

    pub fn show_fatal_error(title: &str, message: &str) {
        let wide_title = to_wide(title);
        let wide_msg = to_wide(message);
        unsafe {
            MessageBoxW(
                ptr::null_mut(),
                wide_msg.as_ptr(),
                wide_title.as_ptr(),
                MB_OK | MB_ICONERROR,
            );
        }
    }
}

#[cfg(not(windows))]
mod imp {
    use std::ffi::c_void;

    pub fn set_app_user_model_id(_id: &str) {}
    pub fn apply_titlebar_theme(_hwnd_raw: *mut c_void, _dark: bool) {}
    pub fn open_path_shell(_path: &str) -> Result<(), String> {
        Err("Windows 전용 기능입니다.".to_string())
    }
    pub fn show_fatal_error(title: &str, message: &str) {
        eprintln!("{title}: {message}");
    }
}

pub use imp::{apply_titlebar_theme, open_path_shell, set_app_user_model_id, show_fatal_error};
