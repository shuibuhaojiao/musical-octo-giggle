"""Minimal interactive runner for RunningHub image generation tasks."""
import os
import sys
import importlib.util
from pathlib import Path

from dotenv import load_dotenv


SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

try:
    from main import (
        WORK_DIR,
        DEFAULT_BASE_URL,
        submit_text_to_image,
        submit_image_edit,
        poll_task,
        extract_image_urls,
        download_image_file,
    )
except ModuleNotFoundError:
    main_path = SCRIPT_DIR / "main.py"
    spec = importlib.util.spec_from_file_location("main_local", main_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法加载 main.py: {main_path}")
    main_local = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(main_local)

    WORK_DIR = main_local.WORK_DIR
    DEFAULT_BASE_URL = main_local.DEFAULT_BASE_URL
    submit_text_to_image = main_local.submit_text_to_image
    submit_image_edit = main_local.submit_image_edit
    poll_task = main_local.poll_task
    extract_image_urls = main_local.extract_image_urls
    download_image_file = main_local.download_image_file


DEFAULT_TEXT_PROMPT = "一只橘猫在窗边晒太阳，电影感，柔和光影，超清细节"
DEFAULT_EDIT_PROMPT = (
    "基于原图风格，将老奶奶替换为一只年迈慈祥的猴子奶奶，她穿着格子围裙，"
    "正用香蕉制作晚餐，锅里是香蕉炖菜或香蕉泥。"
    "厨房环境保持不变：木制家具、悬挂的辣椒大蒜、陶罐、篮子里的新鲜蔬菜。"
    "窗外阳光温暖，整体氛围依旧温馨宁静。风格为手绘水彩插画，色彩柔和，细节丰富，充满家庭温情。"
)
DEFAULT_IMAGE = str((WORK_DIR / "lao.png").resolve())
DEFAULT_RESOLUTION = "1k"
OUTPUT_DIR = WORK_DIR / "outputs"
POLL_INTERVAL_SEC = 20


def ask(prompt: str, default: str | None = None) -> str:
    raw = input(f"{prompt}{f' [{default}]' if default else ''}: ").strip()
    return raw if raw else (default or "")


def ask_optional_int(prompt: str) -> int | None:
    while True:
        raw = ask(prompt, "")
        if not raw:
            return None
        try:
            value = int(raw)
        except ValueError:
            print("请输入整数，或直接回车跳过")
            continue
        if value <= 0:
            print("请输入大于 0 的整数")
            continue
        return value


def ask_int_with_default(prompt: str, default: int) -> int:
    while True:
        raw = ask(prompt, str(default))
        try:
            value = int(raw)
        except ValueError:
            print("请输入整数")
            continue
        if value <= 0:
            print("请输入大于 0 的整数")
            continue
        return value


def ask_mode() -> str:
    while True:
        mode = ask("请选择要调用的函数(1/2)", "1")
        if mode in {"1", "2"}:
            return mode
        print("请输入 1/2")


def resolve_runtime_config() -> tuple[str, str]:
    work_dir = Path(__file__).resolve().parent
    root_dir = work_dir.parent
    load_dotenv(work_dir / ".env")
    load_dotenv(root_dir / ".env")

    api_key = (
        os.getenv("RUNNINGHUB_API_KEY")
        or os.getenv("ARK_API_KEY")
        or os.getenv("API_KEY")
        or ""
    )
    base_url = os.getenv("RUNNINGHUB_BASE_URL") or DEFAULT_BASE_URL
    if not api_key:
        raise RuntimeError("缺少 RUNNINGHUB_API_KEY（或 ARK_API_KEY/API_KEY），请先在 .env 中配置")
    return api_key, base_url


def submit_task_by_mode(mode: str, api_key: str, base_url: str) -> str:
    resolution = ask("分辨率/清晰度(如 1k/2k/4k)", DEFAULT_RESOLUTION)
    width = ask_optional_int("图片宽度(可选，留空跳过)")
    height = ask_optional_int("图片高度(可选，留空跳过)")

    if mode == "1":
        prompt = ask("请输入提示词", DEFAULT_TEXT_PROMPT)
        return submit_text_to_image(
            prompt=prompt,
            api_key=api_key,
            base_url=base_url,
            resolution=resolution,
            width=width,
            height=height,
        )

    image_ref = ask("原始图片路径/URL", DEFAULT_IMAGE)
    prompt = ask("请输入编辑提示词", DEFAULT_EDIT_PROMPT)
    return submit_image_edit(
        prompt=prompt,
        image_urls=[image_ref],
        api_key=api_key,
        base_url=base_url,
        resolution=resolution,
        width=width,
        height=height,
    )


def main() -> None:
    api_key, base_url = resolve_runtime_config()

    print("=" * 60)
    print("图片生成统一入口（RunningHub）")
    print("1) submit_text_to_image（文生图）")
    print("2) submit_image_edit（图生图）")
    print("=" * 60)

    mode = ask_mode()
    timeout_sec = ask_int_with_default("最大等待时长(秒)", 600)
    file_prefix = ask("保存文件名前缀", "rhart")

    task_id = submit_task_by_mode(mode=mode, api_key=api_key, base_url=base_url)
    print(f"任务已提交，task_id={task_id}")
    print(f"轮询间隔固定为: {POLL_INTERVAL_SEC}s")

    result = poll_task(
        task_id=task_id,
        api_key=api_key,
        base_url=base_url,
        interval_sec=POLL_INTERVAL_SEC,
        timeout_sec=timeout_sec,
    )

    status = str(result.get("status", "")).upper()
    if status != "SUCCESS":
        print("❌ 任务失败")
        print(result.get("errorMessage", "未知错误"))
        return

    print("✅ 任务成功")
    urls = extract_image_urls(result)
    if not urls:
        print("任务成功但未返回图片 URL")
        return

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    for index, image_url in enumerate(urls, start=1):
        save_name = f"{file_prefix}_{index:02d}.png"
        save_path = str((OUTPUT_DIR / save_name).resolve())
        download_image_file(image_url, save_path)
        print(f"已保存到: {save_path}")
        print(f"URL: {image_url}")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"❌ 执行失败: {exc}")
