use std::collections::{HashMap, VecDeque};
use std::path::Path;
use std::sync::Mutex;

const MAX_CACHE_ENTRIES: usize = 256;

#[derive(Default)]
struct CacheInner {
    map: HashMap<String, String>,
    order: VecDeque<String>,
}

#[derive(Default)]
pub struct IconCache {
    inner: Mutex<CacheInner>,
}

impl IconCache {
    pub fn get_or_extract(&self, name: &str, file_path: &str) -> String {
        let key = Path::new(name)
            .extension()
            .and_then(|e| e.to_str())
            .map(|e| format!(".{}", e.to_ascii_lowercase()))
            .unwrap_or_default();

        if let Ok(guard) = self.inner.lock() {
            if let Some(cached) = guard.map.get(&key) {
                return cached.clone();
            }
        }

        let extracted = extract_small_icon_data_url(file_path, &key);

        if let Ok(mut guard) = self.inner.lock() {
            if let Some(cached) = guard.map.get(&key) {
                return cached.clone();
            }
            if guard.map.len() >= MAX_CACHE_ENTRIES {
                if let Some(oldest) = guard.order.pop_front() {
                    guard.map.remove(&oldest);
                }
            }
            guard.order.push_back(key.clone());
            guard.map.insert(key, extracted.clone());
        }

        extracted
    }
}

#[cfg(windows)]
fn extract_small_icon_data_url(file_path: &str, ext: &str) -> String {
    use base64::Engine as _;
    use std::ffi::c_void;
    use std::iter::once;
    use std::mem::{size_of, zeroed};
    use std::os::windows::ffi::OsStrExt;
    use std::ptr;

    use windows_sys::Win32::Graphics::Gdi::{
        DeleteObject, GetDC, GetDIBits, GetObjectW, ReleaseDC, BITMAP, BITMAPINFO,
        BITMAPINFOHEADER, BI_RGB, DIB_RGB_COLORS,
    };
    use windows_sys::Win32::Storage::FileSystem::FILE_ATTRIBUTE_NORMAL;
    use windows_sys::Win32::System::Com::{CoInitializeEx, COINIT_APARTMENTTHREADED};
    use windows_sys::Win32::UI::Shell::{
        SHGetFileInfoW, SHFILEINFOW, SHGFI_ICON, SHGFI_SMALLICON, SHGFI_USEFILEATTRIBUTES,
    };
    use windows_sys::Win32::UI::WindowsAndMessaging::{DestroyIcon, GetIconInfo, ICONINFO};

    fn to_wide(s: &str) -> Vec<u16> {
        std::ffi::OsStr::new(s).encode_wide().chain(once(0)).collect()
    }

    unsafe {
        let _ = CoInitializeEx(ptr::null(), COINIT_APARTMENTTHREADED as u32);

        let mut shfi: SHFILEINFOW = zeroed();
        let probe = if !ext.is_empty() {
            format!("file{ext}")
        } else {
            file_path.to_string()
        };
        let wide_probe = to_wide(&probe);
        let ok = SHGetFileInfoW(
            wide_probe.as_ptr(),
            FILE_ATTRIBUTE_NORMAL,
            &mut shfi,
            size_of::<SHFILEINFOW>() as u32,
            SHGFI_ICON | SHGFI_SMALLICON | SHGFI_USEFILEATTRIBUTES,
        );
        if ok == 0 || shfi.hIcon.is_null() {
            let wide_real = to_wide(file_path);
            let ok2 = SHGetFileInfoW(
                wide_real.as_ptr(),
                0,
                &mut shfi,
                size_of::<SHFILEINFOW>() as u32,
                SHGFI_ICON | SHGFI_SMALLICON,
            );
            if ok2 == 0 || shfi.hIcon.is_null() {
                return String::new();
            }
        }

        let hicon = shfi.hIcon;
        let mut icon_info: ICONINFO = zeroed();
        if GetIconInfo(hicon, &mut icon_info) == 0 {
            DestroyIcon(hicon);
            return String::new();
        }

        let mut result = String::new();
        let target_bmp = if !icon_info.hbmColor.is_null() {
            icon_info.hbmColor
        } else {
            icon_info.hbmMask
        };

        if !target_bmp.is_null() {
            let mut bm: BITMAP = zeroed();
            if GetObjectW(
                target_bmp,
                size_of::<BITMAP>() as i32,
                (&mut bm as *mut BITMAP).cast::<c_void>(),
            ) > 0
            {
                let width = bm.bmWidth.max(1) as u32;
                let height = if icon_info.hbmColor.is_null() {
                    (bm.bmHeight / 2).max(1) as u32
                } else {
                    bm.bmHeight.max(1) as u32
                };

                let dc = GetDC(ptr::null_mut());
                if !dc.is_null() {
                    let mut bmi: BITMAPINFO = zeroed();
                    bmi.bmiHeader.biSize = size_of::<BITMAPINFOHEADER>() as u32;
                    bmi.bmiHeader.biWidth = width as i32;
                    bmi.bmiHeader.biHeight = -(height as i32); // top-down DIB
                    bmi.bmiHeader.biPlanes = 1;
                    bmi.bmiHeader.biBitCount = 32;
                    bmi.bmiHeader.biCompression = BI_RGB;

                    let mut bgra = vec![0u8; (width * height * 4) as usize];
                    let lines = GetDIBits(
                        dc,
                        target_bmp,
                        0,
                        height,
                        bgra.as_mut_ptr().cast::<c_void>(),
                        &mut bmi,
                        DIB_RGB_COLORS,
                    );

                    if lines > 0 {
                        let has_alpha = bgra.chunks_exact(4).any(|px| px[3] != 0);
                        if !has_alpha && !icon_info.hbmMask.is_null() {
                            let mut mask_bgra = vec![0u8; (width * height * 4) as usize];
                            let mut mask_bmi = bmi;
                            mask_bmi.bmiHeader.biHeight = -(height as i32);
                            let mask_lines = GetDIBits(
                                dc,
                                icon_info.hbmMask,
                                0,
                                height,
                                mask_bgra.as_mut_ptr().cast::<c_void>(),
                                &mut mask_bmi,
                                DIB_RGB_COLORS,
                            );
                            if mask_lines > 0 {
                                for (px, m) in bgra.chunks_exact_mut(4).zip(mask_bgra.chunks_exact(4)) {
                                    // Mask white (0xFF) = transparent, black (0x00) = opaque
                                    px[3] = if m[0] == 0 { 255 } else { 0 };
                                }
                            } else {
                                for px in bgra.chunks_exact_mut(4) {
                                    px[3] = 255;
                                }
                            }
                        }

                        // Convert BGRA -> RGBA
                        for px in bgra.chunks_exact_mut(4) {
                            px.swap(0, 2);
                        }

                        let mut png_bytes = Vec::new();
                        let encoded_ok = {
                            let mut encoder = png::Encoder::new(&mut png_bytes, width, height);
                            encoder.set_color(png::ColorType::Rgba);
                            encoder.set_depth(png::BitDepth::Eight);
                            encoder
                                .write_header()
                                .and_then(|mut writer| writer.write_image_data(&bgra))
                                .is_ok()
                        };
                        if encoded_ok && !png_bytes.is_empty() {
                            let b64 = base64::engine::general_purpose::STANDARD.encode(&png_bytes);
                            result = format!("data:image/png;base64,{b64}");
                        }
                    }
                    ReleaseDC(ptr::null_mut(), dc);
                }
            }
        }

        if !icon_info.hbmColor.is_null() {
            DeleteObject(icon_info.hbmColor);
        }
        if !icon_info.hbmMask.is_null() {
            DeleteObject(icon_info.hbmMask);
        }
        DestroyIcon(hicon);
        result
    }
}

#[cfg(not(windows))]
fn extract_small_icon_data_url(_file_path: &str, _ext: &str) -> String {
    String::new()
}
