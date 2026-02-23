"""Minimal RunningHub image generation helpers."""
import base64
import mimetypes
import time
from pathlib import Path
from typing import Optional

import requests


WORK_DIR = Path(__file__).resolve().parent
ROOT_DIR = WORK_DIR.parent
DEFAULT_BASE_URL = "https://www.runninghub.cn/openapi/v2"
TEXT_TO_IMAGE_PATH = "/rhart-image-n-pro/text-to-image"
IMAGE_EDIT_PATH = "/rhart-image-n-pro/edit"
QUERY_PATH = "/query"


def _ensure_non_empty(value: str, name: str) -> str:
    text = (value or "").strip()
    if not text:
        raise ValueError(f"{name} 不能为空")
    return text


def _build_headers(api_key: str) -> dict:
    return {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {_ensure_non_empty(api_key, 'api_key')}",
    }


def _build_url(base_url: str, path: str) -> str:
    root = _ensure_non_empty(base_url, "base_url").rstrip("/")
    return f"{root}{path}"


def _to_data_url(local_path: Path) -> str:
    data = local_path.read_bytes()
    mime, _ = mimetypes.guess_type(str(local_path))
    mime = mime or "image/jpeg"
    b64 = base64.b64encode(data).decode("ascii")
    return f"data:{mime};base64,{b64}"


def normalize_image_ref(path_or_url: str) -> str:
    value = _ensure_non_empty(path_or_url, "path_or_url")
    lower = value.lower()
    if lower.startswith("http://") or lower.startswith("https://") or lower.startswith("data:"):
        return value

    path = Path(value)
    candidates = [path]
    if not path.is_absolute():
        candidates.append(WORK_DIR / path)
        candidates.append(ROOT_DIR / path)

    for candidate in candidates:
        if candidate.is_file():
            return _to_data_url(candidate)
    raise ValueError(f"图片不存在或不是有效 URL: {path_or_url}")


def _validate_size(width: Optional[int], height: Optional[int]) -> tuple[Optional[int], Optional[int]]:
    if width is None and height is None:
        return None, None
    if width is None or height is None:
        raise ValueError("width/height 需要同时提供")
    if width <= 0 or height <= 0:
        raise ValueError("width/height 需要为正整数")
    return width, height


def submit_text_to_image(
    *,
    prompt: str,
    api_key: str,
    base_url: str = DEFAULT_BASE_URL,
    resolution: str = "1k",
    width: Optional[int] = None,
    height: Optional[int] = None,
) -> str:
    _ensure_non_empty(prompt, "prompt")
    width, height = _validate_size(width, height)

    payload: dict = {
        "prompt": prompt,
        "resolution": resolution,
    }
    if width is not None and height is not None:
        payload["width"] = width
        payload["height"] = height

    response = requests.post(
        _build_url(base_url, TEXT_TO_IMAGE_PATH),
        headers=_build_headers(api_key),
        json=payload,
        timeout=60,
    )
    response.raise_for_status()
    data = response.json()
    task_id = data.get("taskId")
    if not task_id:
        raise RuntimeError(f"提交成功但未返回 taskId: {data}")
    return str(task_id)


def submit_image_edit(
    *,
    prompt: str,
    image_urls: list[str],
    api_key: str,
    base_url: str = DEFAULT_BASE_URL,
    resolution: str = "1k",
    width: Optional[int] = None,
    height: Optional[int] = None,
) -> str:
    _ensure_non_empty(prompt, "prompt")
    if not image_urls:
        raise ValueError("image_urls 不能为空")
    width, height = _validate_size(width, height)

    normalized_images = [normalize_image_ref(item) for item in image_urls]
    payload: dict = {
        "imageUrls": normalized_images,
        "prompt": prompt,
        "resolution": resolution,
    }
    if width is not None and height is not None:
        payload["width"] = width
        payload["height"] = height

    response = requests.post(
        _build_url(base_url, IMAGE_EDIT_PATH),
        headers=_build_headers(api_key),
        json=payload,
        timeout=90,
    )
    response.raise_for_status()
    data = response.json()
    task_id = data.get("taskId")
    if not task_id:
        raise RuntimeError(f"提交成功但未返回 taskId: {data}")
    return str(task_id)


def query_task(*, task_id: str, api_key: str, base_url: str = DEFAULT_BASE_URL) -> dict:
    _ensure_non_empty(task_id, "task_id")
    response = requests.post(
        _build_url(base_url, QUERY_PATH),
        headers=_build_headers(api_key),
        json={"taskId": task_id},
        timeout=60,
    )
    response.raise_for_status()
    return response.json()


def poll_task(
    *,
    task_id: str,
    api_key: str,
    base_url: str = DEFAULT_BASE_URL,
    interval_sec: int = 20,
    timeout_sec: Optional[int] = None,
) -> dict:
    begin = time.time()
    while True:
        result = query_task(task_id=task_id, api_key=api_key, base_url=base_url)
        status = str(result.get("status", "")).upper()

        if status == "SUCCESS":
            return result
        if status in {"FAILED", "ERROR", "CANCELLED"}:
            return result
        if timeout_sec is not None and (time.time() - begin) >= timeout_sec:
            return {
                "status": "TIMEOUT",
                "errorMessage": f"轮询超时({timeout_sec}s)",
                "results": None,
            }
        time.sleep(max(1, interval_sec))


def extract_image_urls(result: dict) -> list[str]:
    raw_results = result.get("results")
    if not raw_results:
        return []

    urls: list[str] = []
    if isinstance(raw_results, list):
        for item in raw_results:
            if isinstance(item, dict) and item.get("url"):
                urls.append(str(item["url"]))
            elif isinstance(item, str):
                urls.append(item)
    elif isinstance(raw_results, dict) and raw_results.get("url"):
        urls.append(str(raw_results["url"]))
    return urls


def download_image_file(image_url: str, save_path: str) -> None:
    _ensure_non_empty(image_url, "image_url")
    _ensure_non_empty(save_path, "save_path")

    response = requests.get(image_url, stream=True, timeout=120)
    response.raise_for_status()
    target = Path(save_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("wb") as file:
        for chunk in response.iter_content(chunk_size=8192):
            if chunk:
                file.write(chunk)
