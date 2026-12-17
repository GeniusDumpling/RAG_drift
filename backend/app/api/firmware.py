from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException

from app.core.config import Settings, get_settings

router = APIRouter(prefix="/firmware", tags=["firmware"])
SOURCE_TYPES = {".c", ".cpp", ".h", ".hpp"}


@router.get("")
def browse_firmware(settings: Annotated[Settings, Depends(get_settings)], path: str = "") -> dict:
    target = settings.firmware_code_dir
    if not target.is_dir():
        raise HTTPException(503, "飞控代码目录未配置或不可用")
    try:
        for part in path.split("/") if path else []:
            if not part or part.startswith(".") or "\\" in part or "\x00" in part:
                raise HTTPException(400, "无效路径")
            target = target / part
            if target.is_symlink():
                raise HTTPException(404, "路径不存在")
        if target.is_dir():
            entries = []
            for child in target.iterdir():
                if child.name.startswith(".") or child.is_symlink():
                    continue
                if child.is_dir():
                    entries.append({"name": child.name, "size": None})
                elif child.suffix in SOURCE_TYPES and child.is_file():
                    entries.append({"name": child.name, "size": child.stat().st_size})
            entries.sort(key=lambda item: (item["size"] is not None, item["name"].casefold()))
            return {"entries": entries}
        if target.suffix in SOURCE_TYPES and target.is_file():
            return {"source": target.read_text(encoding="utf-8-sig", errors="replace")}
    except OSError as exc:
        raise HTTPException(404, "无法读取该路径") from exc
    raise HTTPException(404, "源码不存在")
