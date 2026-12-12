"""重建士小信·大表情版，依次执行封装、回读及预览。"""

import argparse
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent


def run(script, *args):
    command = [sys.executable, "-B", str(ROOT / "scripts" / script), *args]
    subprocess.run(command, cwd=ROOT, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    levels = parser.add_mutually_exclusive_group()
    levels.add_argument("--from-png", action="store_true", help="从 PNG 五档母版及现有热点表直接打包")
    levels.add_argument("--from-masters", action="store_true", help="从人工编辑的透明母版下采样")
    parser.add_argument("--role", help="仅重新渲染一款，例如 Hand 或 IBeam")
    args = parser.parse_args()
    if args.from_png and args.role:
        parser.error("--from-png 直接打包全部现有 PNG，无需 --role。")
    if not args.from_png:
        options = ["--role", args.role] if args.role else []
        if args.from_masters:
            options.append("--from-masters")
        run("render_art.py", *options)
    run("package_theme.py")
    run("verify_theme.py")
    run("make_previews.py")


if __name__ == "__main__":
    main()
