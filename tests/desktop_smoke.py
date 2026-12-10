"""Opt-in Windows UI check. Run with Python Playwright and a built Filo (Tauri v2 / WebView2) executable."""
import json
import os
from pathlib import Path
from organizer import APP_ROOT
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from contextlib import ExitStack
from datetime import datetime

from tests.test_search import isolated_instance


def verify(executable,everything):
    from playwright.sync_api import sync_playwright, expect

    with TemporaryDirectory(prefix="organizer-ui-",ignore_cleanup_errors=True) as temporary, ExitStack() as resources:
        base=Path(temporary)
        downloads,extra,state,profile=(base/k for k in ("Downloads","Projects","State","Profile"))
        for path in (downloads,extra,state):
            path.mkdir()
        for name in ("여름 프로젝트 1주차 보고서.txt","여름 프로젝트 2주차 보고서.txt","여름 프로젝트 3주차 보고서.txt","달빛정원_견적.xlsx","달빛정원_시안.png","달빛정원_일정.pdf","무제.txt"):
            (extra/name).write_text(name,encoding="utf-8")
        (downloads/"제외한 위치.txt").touch()
        (extra/"보관").mkdir()
        (extra/"보관"/"옛 문서.txt").touch()
        (state/"download-settings.json").write_text(json.dumps({"roots":[str(downloads),str(extra)]}),encoding="utf-8")
        inbox=base/"Search"
        inbox.mkdir()
        prefix="ui-check-"+base.name
        folder=inbox/(prefix+".folder")
        folder.mkdir()
        marker=inbox/"opened.marker"
        script=inbox/(prefix+".cmd")
        script.write_text('@echo off\necho opened>"%~dp0opened.marker"\n',encoding="ascii")
        for i in range(50):(inbox/f"{prefix}-{i:02}.txt").touch()
        env=dict(os.environ,MOA_HOME=str(state),MOA_DOWNLOADS=str(downloads),MOA_EVERYTHING_INSTANCE=base.name)
        env.pop("MOA_EVERYTHING_DLL",None)
        env.pop("ELECTRON_RUN_AS_NODE",None)
        def launch():
            return subprocess.Popen([executable,"--remote-debugging-port=0","--remote-debugging-address=127.0.0.1",
                                     "--user-data-dir="+str(profile)],
                                    env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)

        def connect(playwright,process):
            deadline=monotonic()+25
            candidates=(profile/"EBWebView"/"DevToolsActivePort", profile/"DevToolsActivePort")
            port_file=None
            while port_file is None and process.poll() is None and monotonic()<deadline:
                for candidate in candidates:
                    if candidate.exists():
                        port_file=candidate
                        break
                if port_file is None:
                    sleep(.1)
            if port_file is None:
                raise RuntimeError("WebView2 DevToolsActivePort file did not appear within timeout")
            port=port_file.read_text().splitlines()[0]
            browser=playwright.chromium.connect_over_cdp("http://127.0.0.1:"+port)
            context=browser.contexts[0]
            return context.pages[0] if context.pages else context.wait_for_event("page")

        process=launch()
        try:
            with sync_playwright() as playwright:
                page=connect(playwright,process)
                page.wait_for_selector("#external-query")
                errors=[]
                page.on("pageerror",lambda error:errors.append(str(error)))
                expect(page.locator("#external-query")).to_be_focused()
                assert not (state/"feedback.sqlite3").exists()
                page.get_by_role("button",name="설정",exact=True).click()
                dialog=page.get_by_role("dialog")
                expect(dialog.get_by_role("radio",name="시스템")).to_be_checked()
                expect(dialog.get_by_role("radio",name="작게")).to_be_checked()
                startup_theme=page.locator("html").get_attribute("data-theme")
                assert startup_theme==page.evaluate("window.desktop.appearance('system','small')")
                pixel_ratio=page.evaluate("devicePixelRatio")
                for label in ("보통","크게"):
                    dialog.get_by_role("radio",name=label).check()
                    page.wait_for_function("r=>devicePixelRatio>r",arg=pixel_ratio)
                    pixel_ratio=page.evaluate("devicePixelRatio")
                dialog.get_by_role("radio",name="작게").check()
                for label,theme in (("라이트","light"),("다크","dark")):
                    dialog.get_by_role("radio",name=label).check()
                    expect(page.locator("html")).to_have_attribute("data-theme",theme)
                    expect(page.locator(".brand-"+theme)).to_be_visible()
                dialog.get_by_role("button",name="닫기",exact=True).last.click()
                search=page.locator("#external-query")
                search.fill("discarded-query")
                search.fill(prefix)
                expect(page.locator("#search-meta")).to_contain_text("자동 재시도")
                expect(page.locator("#search-rows tr")).to_have_count(0)
                resources.enter_context(isolated_instance(everything,base,inbox,base.name))
                rows=page.locator("#search-rows tr")
                expect(rows).to_have_count(52,timeout=25000)
                expect(page.locator("#search-meta")).to_contain_text("Everything 1.5 SDK")
                expect(page.locator("#search-rows img").first).to_be_visible()
                directory=page.get_by_role("button",name=folder.name+" 폴더 열기",exact=True)
                expect(directory.locator(".result-folder")).to_be_visible()
                height=rows.first.bounding_box()["height"]
                viewport=page.locator(".search-list .table-scroll").bounding_box()["height"]
                assert 25<=height<=26 and viewport/height>=20,(height,viewport)
                print(f"Search row {height:g}px; {int((viewport-24)//height)} complete rows fit")
                # Observe the completed real Windows shell dispatch for a temporary directory.
                page.evaluate("""() => {
                    const invoke=call;
                    call=async (action,args)=>{
                        const result=await invoke(action,args);
                        if(action==="openSearchResult")window.openedResult=args.id;
                        return result;
                    };
                }""")
                await_id=directory.get_attribute("data-open-result")
                directory.locator("xpath=ancestor::tr").locator(".search-path span").click()
                expect(page.locator("#selected-path")).to_contain_text(str(folder))
                expect(page.locator("#selected-modified")).to_contain_text(str(datetime.fromtimestamp(folder.stat().st_mtime).year))
                directory.locator(".entry-text").click()
                assert not page.evaluate("Boolean(window.openedResult)")
                directory.locator(".entry-text").dblclick()
                page.wait_for_function("id=>window.openedResult===id",arg=await_id)
                launch_file=page.get_by_role("button",name=script.name+" 파일 열기",exact=True)
                name_text=launch_file.locator(".entry-text")
                glyph=launch_file.locator("img,i").first
                glyph.dblclick()
                bounds=launch_file.bounding_box()
                launch_file.dblclick(position={"x":bounds["width"]-3,"y":8})
                assert not marker.exists()
                expect(launch_file).to_have_attribute("aria-pressed","true")
                expect(page.locator("#selected-path")).to_contain_text(str(script))
                expect(page.locator("#selected-modified")).to_contain_text(str(datetime.fromtimestamp(script.stat().st_mtime).year))
                name_text.click()
                expect(launch_file).to_have_attribute("aria-pressed","true")
                assert not marker.exists()
                name_text.dblclick()
                deadline=monotonic()+5
                while not marker.exists() and monotonic()<deadline:sleep(.05)
                assert marker.exists(),"The selected test file did not run"
                target=page.get_by_role("button",name=prefix+"-00.txt 파일 열기",exact=True)
                target.locator(".entry-text").click()
                page.wait_for_timeout(1100)
                target.locator(".entry-text").click()
                editor=page.get_by_role("textbox",name="새 이름")
                expect(editor).to_be_visible()
                renamed=prefix+"-00-updated.txt"
                editor.fill(renamed)
                editor.press("Enter")
                expect(page.get_by_role("button",name=renamed+" 파일 열기",exact=True)).to_be_visible()
                assert (inbox/renamed).is_file() and not (inbox/(prefix+"-00.txt")).exists()
                expect(page.locator("#selected-path")).to_contain_text(str(inbox/renamed))
                stale=await_id
                # Keep the Windows user's clipboard intact while checking which path is copied.
                copy=page.locator("[data-copy-path]").first
                path=copy.get_attribute("data-copy-path")
                assert page.evaluate("typeof navigator.clipboard.writeText")== "function"
                page.evaluate("navigator.clipboard.writeText=async text=>{window.copiedPath=text}")
                copy.press("Enter")
                expect(page.locator("#toast")).to_contain_text("경로를 복사")
                assert page.evaluate("window.copiedPath")==path
                resources.close()
                search.fill(prefix+"-00")
                expect(page.locator("#search-meta")).to_contain_text("자동 재시도",timeout=15000)
                resources.enter_context(isolated_instance(everything,base,inbox,base.name))
                expect(rows).to_have_count(1,timeout=20000)
                expect(rows.first).to_contain_text(renamed)
                search.fill("")
                expect(page.locator("#search-rows tr")).to_have_count(0)
                expect(page.locator("#search-selection")).to_be_hidden()
                assert not page.evaluate("id=>window.desktop.call('openSearchResult',{id})",stale)["ok"]
                page.get_by_role("button",name="파일 정리하기").click()
                dialog=page.get_by_role("dialog")
                expect(dialog.get_by_role("radio",name="균형",exact=True)).to_be_checked()
                descriptions=set()
                for label in ("엄격하게","폭넓게","균형"):
                    dialog.get_by_role("radio",name=label,exact=True).check()
                    descriptions.add(dialog.locator("#min-description").inner_text())
                assert len(descriptions)==3
                dialog.locator('[value="new"]').check()
                dialog.get_by_role("button",name="분석 시작").click()
                expect(page.locator("#root-path summary")).to_contain_text("외 1개")
                page.locator("#root-path summary").click()
                expect(page.locator("#root-path li")).to_have_text([str(downloads),str(extra)])
                page.get_by_role("button",name="정리할 폴더 변경").click()
                dialog.locator("[data-remove-root]").first.click()
                expect(dialog.locator("#source-roots")).not_to_contain_text(str(downloads))
                dialog.get_by_role("button",name="분석 시작").click()
                expect(page.locator("#root-path summary")).to_contain_text(str(extra))
                groups=page.locator("#folder-tree details")
                expect(groups).to_have_count(3)
                expect(page.locator("#folder-tree details[open]")).to_have_count(0)
                summary=page.locator("#folder-tree summary").filter(has_text="달빛정원")
                folder_check=summary.get_by_role("checkbox")
                expect(summary).to_have_attribute("title",str(extra/"달빛정원"))
                expect(summary.locator(".folder-location")).to_have_text(str(extra/"달빛정원"))
                expect(folder_check).to_be_checked()
                folder_check.uncheck()
                expect(page.locator("#review-count")).to_have_text("폴더 1개 · 파일 3개 선택")
                expect(page.locator("#folder-tree details[open]")).to_have_count(0)
                folder_check.check()
                summary.locator("small").click()
                page.locator("#folder-tree summary").filter(has_text="여름 프로젝트").press("Enter")
                expect(page.locator("#folder-tree details[open]")).to_have_count(2)
                expect(page.get_by_role("heading",name="파일 정리",exact=True)).to_be_visible()
                expect(page.locator("#folder-tree .branch-file img.shell-icon").first).to_be_visible()
                row_height=page.locator("#folder-tree .branch-file").first.bounding_box()["height"]
                assert height<row_height<=height+7,(height,row_height)
                tree_file=page.get_by_role("button",name="여름 프로젝트 1주차 보고서.txt 파일 열기",exact=True)
                page.evaluate("""() => {
                    const invoke=call;
                    window.reviewOpens=[];
                    call=(action,args)=>{
                        if(action==="openReviewEntry"){window.reviewOpens.push(args);return Promise.resolve(true);}
                        return invoke(action,args);
                    };
                }""")
                tree_file.locator(".shell-icon").dblclick()
                width=tree_file.bounding_box()["width"]
                tree_file.dblclick(position={"x":width-2,"y":10})
                expect(tree_file).to_have_attribute("aria-pressed","false")
                assert not page.evaluate("window.reviewOpens.length")
                tree_file.locator(".entry-text").dblclick()
                assert page.evaluate("window.reviewOpens.length")==1
                tree_file.press("F2")
                editor=page.get_by_role("textbox",name="새 이름")
                tree_name="여름 프로젝트 1주차 수정 보고서.txt"
                editor.fill(tree_name)
                editor.press("Enter")
                expect(page.get_by_role("button",name=tree_name+" 파일 열기",exact=True)).to_be_visible()
                assert (extra/tree_name).is_file() and not (extra/"여름 프로젝트 1주차 보고서.txt").exists()
                summary=page.locator("#folder-tree summary").filter(has_text="달빛정원")
                summary.locator(".result-folder").dblclick()
                summary.locator("small").dblclick()
                expect(summary.locator("[data-entry]")).to_have_attribute("aria-pressed","false")
                expect(summary.locator("..")).to_have_attribute("open","")
                assert page.evaluate("window.reviewOpens.length")==1
                summary.press("F2")
                editor=page.get_by_role("textbox",name="새 이름")
                editor.fill("취소할 변경")
                editor.press("Escape")
                expect(summary).to_be_visible()
                label=page.locator('[data-entry="proposal"] .entry-text').filter(has_text="달빛정원")
                label.click()
                label.locator("..").press("F2")
                editor.fill("달빛정원 납품")
                editor.press("Enter")
                expect(page.locator("#folder-tree summary").filter(has_text="달빛정원 납품")).to_be_visible()
                expect(page.locator("#review-count")).to_have_text("폴더 2개 · 파일 6개 선택")
                page.locator("#move-selected").click()
                expect(dialog.locator(".move-row")).to_have_count(6)
                dialog.get_by_role("button",name="취소",exact=True).click()
                filter_box=page.get_by_role("searchbox",name="현재 목록에서 파일명 필터")
                filter_box.fill("무제")
                expect(page.locator("#move-selected")).to_be_disabled()
                filter_box.fill("2주차")
                expect(page.locator("#review-count")).to_have_text("폴더 1개 · 파일 1개 선택")
                page.locator("#move-selected").click()
                expect(dialog.locator(".move-row")).to_contain_text("고유 파일 3개")
                expect(dialog.get_by_role("button",name="1개 파일 이동")).to_have_count(0)
                dialog.get_by_role("button",name="취소",exact=True).click()
                filter_box.fill("여름 프로젝트")
                box=page.get_by_role("checkbox",name=tree_name+" 선택")
                box.uncheck()
                assert page.locator("[data-folder-check]").evaluate("(el)=>el.indeterminate")
                expect(page.locator("#move-selected")).to_be_enabled()
                expect(page.locator("#review-hint")).to_contain_text("2개 보류")
                box.check()
                expect(page.locator("#review-count")).to_have_text("폴더 1개 · 파일 3개 선택")
                for idx,title in enumerate(("여름 프로젝트","달빛정원")):
                    if idx>0:
                        page.get_by_role("button",name="파일 정리하기").first.click()
                        dialog.get_by_role("button",name="분석 시작").click()
                        filter_box=page.get_by_role("searchbox",name="현재 목록에서 파일명 필터")
                    filter_box.fill(title)
                    page.locator("#move-selected").click()
                    expect(dialog.locator(".move-row")).to_have_count(3)
                    dialog.get_by_role("button",name="3개 파일 이동",exact=True).click()
                    expect(dialog.get_by_role("heading",name="파일 처리 결과")).to_be_visible()
                    destination=extra/("달빛정원 납품" if title=="달빛정원" else title)
                    assert len(list(destination.iterdir()))==3
                    dialog.get_by_role("button",name="닫기",exact=True).last.click()
                assert not errors,errors
                page.get_by_role("button",name="설정",exact=True).click()
                dialog.get_by_role("radio",name="크게").check()
                page.wait_for_function("r=>Math.abs(devicePixelRatio-r)<0.01",arg=pixel_ratio)
                page.close()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.terminate()
                    process.wait(timeout=8)
                sleep(.5)
                (profile/"DevToolsActivePort").unlink(missing_ok=True)
                (profile/"EBWebView"/"DevToolsActivePort").unlink(missing_ok=True)
                process=launch()
                page=connect(playwright,process)
                dialog=page.get_by_role("dialog")
                page.wait_for_function("r=>Math.abs(devicePixelRatio-r)<0.01",arg=pixel_ratio)
                page.get_by_role("button",name="최근 정리",exact=True).click()
                expect(page.locator("html")).to_have_attribute("data-theme","dark")
                records=dialog.locator("[data-history]")
                expect(records).to_have_count(4)
                records.nth(1).click()
                expect(dialog.locator(".move-row")).to_have_count(3)
                dialog.get_by_role("button",name="이 작업 복원 미리보기").click()
                dialog.get_by_role("button",name="3개 파일 복원",exact=True).click()
                expect(dialog.get_by_role("heading",name="파일 처리 결과")).to_be_visible()
                assert not (extra/"여름 프로젝트").exists()
                assert len(list(extra.glob("여름 프로젝트*.txt")))==3
                assert len(list((extra/"달빛정원 납품").iterdir()))==3
                assert (extra/"보관"/"옛 문서.txt").exists()
                dialog.get_by_role("button",name="닫기",exact=True).last.click()
                existing=extra/"여름 프로젝트"
                existing.mkdir()
                page.get_by_role("button",name="파일 정리하기").first.click()
                dialog.locator('[value="reuse"]').check()
                dialog.get_by_role("button",name="분석 시작").click()
                single=page.get_by_role("searchbox",name="현재 목록에서 파일명 필터")
                single.fill("2주차")
                expect(page.locator("#folder-tree summary")).to_contain_text("기존 폴더")
                expect(page.locator("#folder-tree summary")).to_have_attribute("title",str(existing))
                expect(page.locator("#folder-tree summary .folder-location")).to_have_text(str(existing))
                shared_reason=page.evaluate("""() => branchReason([
                    {folderEvidence:["보관 파일명","다운로드 출처"]},
                    {folderEvidence:["보관 파일명"]},
                    {folderEvidence:["보관 파일명"]}
                ])""")
                assert shared_reason=="폴더 안의 파일과 이름이 비슷함"
                expect(page.locator("#review-count")).to_have_text("폴더 1개 · 파일 1개 선택")
                folder_button=page.locator('[data-entry="folder"]')
                folder_button.locator(".entry-text").click()
                folder_button.press("F2")
                editor=page.get_by_role("textbox",name="새 이름")
                editor.fill("여름 보관함")
                editor.press("Enter")
                expect(folder_button).to_have_text("여름 보관함")
                assert not existing.exists()
                existing=extra/"여름 보관함"
                assert existing.is_dir()
                page.locator("#move-selected").click()
                dialog.get_by_role("button",name="1개 파일 이동",exact=True).click()
                expect(dialog.get_by_role("heading",name="파일 처리 결과")).to_be_visible()
                assert len(list(existing.iterdir()))==1
                dialog.get_by_role("button",name="닫기",exact=True).last.click()
                page.get_by_role("button",name="이동 되돌리기",exact=True).click()
                dialog.get_by_role("button",name="1개 파일 복원",exact=True).click()
                expect(dialog.get_by_role("heading",name="파일 처리 결과")).to_be_visible()
                assert existing.is_dir() and not list(existing.iterdir())
                dialog.get_by_role("button",name="닫기",exact=True).last.click()
                page.get_by_role("button",name="파일 정리하기").first.click()
                dialog.locator("#extra-options summary").click()
                dialog.locator("#opt-extension").check()
                expect(dialog.locator("#min-confidence")).to_be_hidden()
                dialog.get_by_role("button",name="분석 시작").click()
                expect(page.locator("#folder-tree summary").filter(has_text="TXT")).to_have_count(1)
                page.locator("#folder-tree summary").filter(has_text="TXT").locator("small").click()
                expect(page.get_by_text("확장자 · TXT",exact=True)).to_be_visible()
                print("PASS: search, folder tree, minimum, two moves, restart, older-batch restore and single-file reuse")
                page.close()
        finally:
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.terminate()
                process.wait(timeout=8)


if __name__=="__main__":
    verify(sys.argv[1],sys.argv[2] if len(sys.argv)>2 else APP_ROOT/"vendor"/"everything"/"Everything.exe")
