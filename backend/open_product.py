"""从本机启动已授权的产品管理端。一次性票据只在浏览器片段中短暂传递。"""
import os

from edu.product import issue_ticket


def main() -> None:
    if os.getenv("KAKI_DATA_DIR"):
        raise SystemExit("请在日常环境中打开管理端。")
    url = "http://127.0.0.1:5174/admin#access=" + issue_ticket()
    try:
        os.startfile(url)
    except OSError:
        raise SystemExit("无法打开系统默认浏览器，请检查默认浏览器设置。") from None


if __name__ == "__main__":
    main()
