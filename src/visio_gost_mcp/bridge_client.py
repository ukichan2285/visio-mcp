"""
HTTP-клиент для связи с Windows VM Visio Bridge.

Повторяет архитектуру ``word_bridge_client.py`` из docx-gost-mcp:
- режим ``upload`` — multipart/base64 через HTTP;
- режим ``shared_path`` — передача UNC-путей ``\\tsclient\\home\\...``.
"""

from __future__ import annotations

import base64
import os
from pathlib import Path

import httpx


def linux_path_to_winapps_unc(
    linux_path: Path,
    linux_root: str | None = None,
    win_root: str | None = None,
) -> str:
    """
    Переводит путь хоста Linux (например, ``/home/ivan/docs/out.vsdx``)
    в путь внутри Windows VM от winapps (например, ``\\\\tsclient\\home\\docs\\out.vsdx``).
    """
    l_root = Path(
        linux_root or os.environ.get("WINAPPS_LINUX_ROOT") or Path.home()
    ).resolve()
    w_root = (
        win_root or os.environ.get("WINAPPS_WIN_ROOT") or r"\\tsclient\home"
    ).rstrip("\\/")
    rel = linux_path.resolve().relative_to(l_root)
    rel_win = "\\".join(rel.parts)
    return f"{w_root}\\{rel_win}" if rel_win else w_root


def _bridge_base_url(bridge_url: str | None = None) -> str:
    url = (
        bridge_url
        or os.environ.get("VISIO_BRIDGE_URL")
        or "http://127.0.0.1:8001"
    ).rstrip("/")
    return url


def _transport_mode(mode: str | None = None) -> str:
    return (mode or os.environ.get("VISIO_BRIDGE_MODE") or "upload").lower()


def _visio_bridge_error(url: str, original: Exception) -> RuntimeError:
    return RuntimeError(
        f"Не удалось связаться с мостом Microsoft Visio в Windows VM по адресу {url}: {original}. "
        "Убедитесь, что внутри Windows VM запущен скрипт windows_vm_bridge/vis_win_bridge.py "
        "и задана переменная окружения VISIO_BRIDGE_URL (например, http://192.168.122.x:8001 или http://127.0.0.1:8001). "
        "См. инструкцию: windows_vm_bridge/README_VM_INSTALL.md"
    )


def check_health(bridge_url: str | None = None) -> dict:
    """
    Проверяет доступность моста Visio в VM.

    Возвращает JSON ответ /health или поднимает понятный RuntimeError.
    """
    url = _bridge_base_url(bridge_url)
    try:
        with httpx.Client(timeout=10.0) as client:
            resp = client.get(f"{url}/health")
            resp.raise_for_status()
            return resp.json()
    except Exception as exc:
        raise _visio_bridge_error(url, exc)


def list_masters(bridge_url: str | None = None) -> dict:
    """Возвращает список доступных мастер-фигур Visio (прокси /list_masters)."""
    url = _bridge_base_url(bridge_url)
    try:
        with httpx.Client(timeout=10.0) as client:
            resp = client.get(f"{url}/list_masters")
            resp.raise_for_status()
            return resp.json()
    except Exception as exc:
        raise _visio_bridge_error(url, exc)


def build_and_export(
    spec_dict: dict,
    vsdx_path: str | Path | None = None,
    pdf_path: str | Path | None = None,
    bridge_url: str | None = None,
    transport_mode: str | None = None,
    timeout_sec: float = 120.0,
) -> dict:
    """
    Отправляет спецификацию блок-схемы в Visio Bridge и получает файлы.

    Режим upload (по умолчанию):
        POST /build_and_export с JSON = spec_dict (SpecIn напрямую)
        → {status, vsdx_b64, pdf_b64, warnings}

    Режим shared_path:
        POST /build_and_export_path с JSON {vsdx_win_path, pdf_win_path, spec}
        → {status, vsdx_win_path, pdf_win_path, warnings}

    В режиме upload возвращённые base64-данные сохраняются в ``vsdx_path``/``pdf_path``.
    """
    url = _bridge_base_url(bridge_url)
    mode = _transport_mode(transport_mode)

    try:
        with httpx.Client(timeout=timeout_sec) as client:
            if mode == "shared_path":
                if vsdx_path is None or pdf_path is None:
                    raise ValueError(
                        "В режиме shared_path необходимо указать vsdx_path и pdf_path"
                    )
                win_vsdx = linux_path_to_winapps_unc(Path(vsdx_path))
                win_pdf = linux_path_to_winapps_unc(Path(pdf_path))
                resp = client.post(
                    f"{url}/build_and_export_path",
                    json={
                        "vsdx_win_path": win_vsdx,
                        "pdf_win_path": win_pdf,
                        "spec": spec_dict,
                    },
                )
                resp.raise_for_status()
                data = resp.json()
                return {
                    "status": data.get("status", "ok"),
                    "engine": "microsoft_visio_vm (shared_path)",
                    "vsdx_path": str(Path(vsdx_path).expanduser().resolve()),
                    "pdf_path": str(Path(pdf_path).expanduser().resolve()),
                    "warnings": data.get("warnings", []),
                }

            # Режим upload: тело запроса — сам SpecIn, НЕ обёрнут в {"spec": ...}
            resp = client.post(
                f"{url}/build_and_export",
                json=spec_dict,
            )
            resp.raise_for_status()
            payload = resp.json()

            vsdx_bytes = base64.b64decode(payload["vsdx_b64"])
            pdf_bytes = base64.b64decode(payload["pdf_b64"])

            vsdx_file = (
                Path(vsdx_path).expanduser().resolve()
                if vsdx_path
                else Path.home() / "Documents" / "visio_output.vsdx"
            )
            pdf_file = (
                Path(pdf_path).expanduser().resolve()
                if pdf_path
                else vsdx_file.with_suffix(".pdf")
            )
            vsdx_file.parent.mkdir(parents=True, exist_ok=True)
            pdf_file.parent.mkdir(parents=True, exist_ok=True)
            vsdx_file.write_bytes(vsdx_bytes)
            pdf_file.write_bytes(pdf_bytes)

            return {
                "status": payload.get("status", "ok"),
                "engine": "microsoft_visio_vm (http_upload)",
                "vsdx_path": str(vsdx_file),
                "pdf_path": str(pdf_file),
                "warnings": payload.get("warnings", []),
            }
    except Exception as exc:
        raise _visio_bridge_error(url, exc)
