"""在自己的電腦上替更新檔簽章，然後正式發布。只有簽過的版本，Surface 才會安裝。

python tools/sign-release.py init      第一次使用：建立金鑰。會要求設定密碼
python tools/sign-release.py           簽最新一個等待中的版本並發布
python tools/sign-release.py 126       簽指定的版本

金鑰放在專案資料夾外層的「簽章金鑰」，不會上傳。請另外備份；遺失的話，已安裝的系統就不能再更新，只能用隨身碟重裝。
簽章前會核對：更新檔真的是由這個倉庫的 build.yml、從本機也有的那一筆紀錄建置出來的。"""
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

REPO = "hmgvibe/phosphor"
ROOT = pathlib.Path(__file__).resolve().parent.parent
KEY = ROOT.parent / "簽章金鑰" / "phosphor.key"
PUBLIC = ROOT / "overlay/etc/phosphor-update.pub"
OPENSSL = shutil.which("openssl") or next((p for p in (r"C:\Program Files\Git\ucrt64\bin\openssl.exe", r"C:\Program Files\Git\mingw64\bin\openssl.exe",
                                                       r"C:\Program Files\Git\usr\bin\openssl.exe") if os.path.exists(p)), None)


def sh(*args, check=True):
    p = subprocess.run([str(a) for a in args], capture_output=True, text=True, encoding="utf-8", cwd=ROOT)
    if check and p.returncode:
        sys.exit(f"沒有發布。{args[0]} 失敗：{(p.stderr or p.stdout).strip()[-400:]}")
    return p.stdout.strip() if check else p


def init():
    if KEY.exists() or PUBLIC.exists():
        sys.exit("已經有金鑰了，沒有更動。")
    KEY.parent.mkdir(exist_ok=True)
    print("請設定一組密碼（輸入時不會顯示），每次簽章都要用到。")
    if subprocess.run([OPENSSL, "genpkey", "-algorithm", "ed25519", "-aes-256-cbc", "-out", str(KEY)]).returncode:
        KEY.unlink(missing_ok=True)
        sys.exit("沒有建立金鑰。")
    print("再輸入一次同樣的密碼，用來產生公鑰。")
    if subprocess.run([OPENSSL, "pkey", "-in", str(KEY), "-pubout", "-out", str(PUBLIC)]).returncode:
        KEY.unlink(missing_ok=True)
        PUBLIC.unlink(missing_ok=True)
        sys.exit("密碼不同，金鑰已經刪除，請重新執行。")
    PUBLIC.write_text(PUBLIC.read_text(), newline="\n")
    print(f"完成。\n私鑰：{KEY}\n公鑰：{PUBLIC}\n請把私鑰另外備份到隨身碟，並記住密碼。")


def problems(info, version, commit, known, attested):
    """簽章前的核對，回傳問題清單。"""
    out = []
    if info.get("version") != version or info.get("file") != f"phosphor-{version}.tar.zst" or not re.fullmatch("[0-9a-f]{64}", str(info.get("sha256"))):
        out.append("更新資訊和版本不符")
    if not known:
        out.append(f"本機沒有這一筆紀錄 {commit[:7]}，可能不是你上傳的")
    if not attested:
        out.append("不能證明更新檔是由 build.yml 建置的")
    return out


def sign(version):
    if not KEY.exists() or not PUBLIC.exists():
        sys.exit("還沒有金鑰，請先執行 python tools/sign-release.py init")
    waiting = json.loads(sh("gh", "release", "list", "-R", REPO, "--limit", "20", "--json", "tagName,isDraft"))
    drafts = sorted((int(r["tagName"][6:]) for r in waiting if r["isDraft"] and re.fullmatch(r"build-\d+", r["tagName"])), reverse=True)
    if version is None:
        if not drafts:
            sys.exit("沒有等待簽章的版本。")
        version = drafts[0]
    elif version not in drafts:
        sys.exit(f"版本 {version} 不在等待簽章的清單：{drafts}")
    tag = f"build-{version}"
    commit = json.loads(sh("gh", "release", "view", tag, "-R", REPO, "--json", "targetCommitish"))["targetCommitish"]
    with tempfile.TemporaryDirectory() as d:
        sh("gh", "release", "download", tag, "-R", REPO, "-p", "update.json", "-D", d)
        file = pathlib.Path(d, "update.json")
        info = json.loads(file.read_text(encoding="utf-8"))
        known = re.fullmatch("[0-9a-f]{40}", commit) and sh("git", "merge-base", "--is-ancestor", commit, "main", check=False).returncode == 0
        attested = known and sh("gh", "attestation", "verify", file, "-R", REPO, "--signer-workflow", f"{REPO}/.github/workflows/build.yml",
                                "--source-digest", commit, "--deny-self-hosted-runners", check=False).returncode == 0
        bad = problems(info, version, commit, known, attested)
        if bad:
            sys.exit("沒有簽章：" + "；".join(bad) + "。")
        print(f"版本 {version}\n紀錄：{sh('git', 'log', '-1', '--format=%h %ad %s', '--date=short', commit)}\n"
              f"大小：{info['size'] / 1e6:.0f} MB\n請輸入金鑰的密碼來簽章並發布；不想發布就按 Ctrl+C。")
        sig = pathlib.Path(d, "update.json.sig")
        if subprocess.run([OPENSSL, "pkeyutl", "-sign", "-inkey", str(KEY), "-rawin", "-in", str(file), "-out", str(sig)]).returncode:
            sys.exit("沒有簽章，也沒有發布。")
        sh(OPENSSL, "pkeyutl", "-verify", "-pubin", "-inkey", PUBLIC, "-rawin", "-in", file, "-sigfile", sig)
        sh("gh", "release", "upload", tag, sig, "-R", REPO, "--clobber")
    sh("gh", "release", "edit", tag, "-R", REPO, "--draft=false", "--latest")
    # 公開倉庫 60 天沒有活動，GitHub 會停用每月排程；重新啟用一次就會重新計算
    sh("gh", "workflow", "enable", "build.yml", "-R", REPO, check=False)
    for n in json.loads(sh("gh", "issue", "list", "-R", REPO, "--author", "app/github-actions", "--search", "等待簽章 in:title", "--json", "number", check=False).stdout or "[]"):
        sh("gh", "issue", "close", n["number"], "-R", REPO, "--comment", f"版本 {version} 已簽章並發布。", check=False)
    print(f"已發布版本 {version}。Surface 上按「檢查更新」就能安裝。")


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if not OPENSSL:
        sys.exit("找不到 openssl，請先安裝 Git for Windows。")
    arg = sys.argv[1] if len(sys.argv) > 1 else ""
    if arg == "init":
        init()
    elif re.fullmatch(r"\d*", arg):
        sign(int(arg) if arg else None)
    else:
        sys.exit(__doc__)
