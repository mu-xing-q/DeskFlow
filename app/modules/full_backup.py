"""一键整包备份与安全恢复（合并普通工作区、常用语、便利贴、外观偏好与原样加密保险库）。"""

from datetime import datetime
from hashlib import sha256
from hmac import compare_digest
import json
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile, TemporaryDirectory
import time
from uuid import uuid4
import zipfile

from app.core.paths import AppPaths
from app.database.workspace import WorkspaceError
from app.modules.workspace_backup import transfer as workspace_transfer
from app.security.vault_records import VaultError
from app.security.vault_store import VaultStore


BUNDLE_FORMAT = "deskflow.fullbackup"
BUNDLE_VERSION = 1
MAX_MEMBER_BYTES = 64 * 1024 * 1024
ALLOWED_MEMBERS = {
    "manifest.json",
    "workspace.json",
    "vault.dfvault",
    "snippets.json",
    "sticky_notes.json",
    "settings.json",
}
# 跨设备/跨系统（Windows <-> macOS）恢复时不覆盖与本机强绑定的字段
_PORTABLE_SETTING_KEYS = (
    "theme", "skin", "startup_page", "close_to_tray",
    "system_interval", "process_interval", "hidden_sampling",
    "cpu_alert", "cpu_threshold", "alert_duration",
    "pet_visible", "pet_style", "pet_size", "pet_opacity",
    "water_reminder", "water_interval", "eye_reminder", "eye_interval",
    "vault_lock_minutes", "vault_clip_seconds",
)


def _sha256_bytes(data: bytes) -> str:
    return sha256(data).hexdigest()


def _atomic_bytes(path: Path, data: bytes, *, private: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if private and os.name == "posix":
            try:
                os.chmod(temporary, 0o600)
            except OSError:
                pass
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _check_destination(paths: AppPaths, file: Path) -> Path:
    resolved = file.resolve()
    root = paths.root.resolve()
    backups = paths.backups.resolve()
    if resolved.is_relative_to(root) and not resolved.is_relative_to(backups):
        raise WorkspaceError("请选择备份目录，或应用数据目录之外的位置。")
    return resolved


def export_full_backup(paths: AppPaths, destination: Path) -> dict:
    """将全部本地数据原子打包为带 SHA-256 校验的 ZIP 备份包（保险库保持原加密格式）。"""
    target = _check_destination(paths, destination)
    target.parent.mkdir(parents=True, exist_ok=True)
    files: dict[str, bytes] = {}
    included: list[str] = []

    with TemporaryDirectory() as tmp:
        ws_json = Path(tmp) / "workspace.json"
        workspace_transfer(paths.workspace, paths.backups, "export", ws_json)
        files["workspace.json"] = ws_json.read_bytes()
        included.append("备忘录/待办/快捷导航")

    vault_store = VaultStore(paths.vault, paths.backups)
    blob = vault_store.encrypted()
    has_vault = blob is not None
    if has_vault:
        # 即使保险库已锁定也能原样打包密文，绝不解密或写入主密码/本机 PIN
        files["vault.dfvault"] = blob
        included.append("加密保险库（保持加密）")

    if paths.snippets.is_file():
        data = paths.snippets.read_bytes()
        if len(data) <= MAX_MEMBER_BYTES:
            files["snippets.json"] = data
            included.append("常用语")

    if paths.stickies.is_file():
        data = paths.stickies.read_bytes()
        if len(data) <= MAX_MEMBER_BYTES:
            files["sticky_notes.json"] = data
            included.append("桌面便利贴")

    if paths.settings.is_file():
        try:
            raw_settings = json.loads(paths.settings.read_text(encoding="utf-8"))
            if isinstance(raw_settings, dict):
                portable = {k: raw_settings[k] for k in _PORTABLE_SETTING_KEYS if k in raw_settings}
                files["settings.json"] = json.dumps(portable, ensure_ascii=False, indent=2).encode("utf-8")
                included.append("外观与桌宠偏好")
        except (OSError, UnicodeError, ValueError):
            pass

    manifest = {
        "format": BUNDLE_FORMAT,
        "version": BUNDLE_VERSION,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "platform": sys.platform,
        "has_vault": has_vault,
        "checksums": {name: _sha256_bytes(payload) for name, payload in sorted(files.items())},
    }
    manifest_bytes = json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")

    temporary = None
    try:
        with NamedTemporaryFile(dir=target.parent, suffix=".tmp", delete=False) as handle:
            temporary = Path(handle.name)
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
            archive.writestr("manifest.json", manifest_bytes)
            for name, payload in sorted(files.items()):
                archive.writestr(name, payload)
        if os.name == "posix":
            try:
                os.chmod(temporary, 0o600)
            except OSError:
                pass
        temporary.replace(target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)

    if has_vault:
        marker = paths.root / "config" / "vault-last-backup.txt"
        try:
            marker.write_text(str(time.time()), encoding="utf-8")
        except OSError:
            pass

    return {"path": target, "included": included, "has_vault": has_vault}


def _read_verified_archive(source: Path) -> tuple[dict, dict[str, bytes]]:
    if not source.is_file():
        raise WorkspaceError("找不到选择的整包备份文件。")
    try:
        with zipfile.ZipFile(source, "r") as archive:
            names = set(archive.namelist())
            if "manifest.json" not in names or "workspace.json" not in names:
                raise WorkspaceError("这不是有效的 DeskFlow 整包备份文件。")
            for info in archive.infolist():
                if info.filename not in ALLOWED_MEMBERS or "/" in info.filename or "\\" in info.filename:
                    raise WorkspaceError("备份包内包含不支持的文件路径，已拒绝导入。")
                if info.file_size > MAX_MEMBER_BYTES:
                    raise WorkspaceError("备份包内单个文件超过 64 MB 上限。")
            manifest_raw = archive.read("manifest.json")
            manifest = json.loads(manifest_raw.decode("utf-8"))
            if (
                not isinstance(manifest, dict)
                or manifest.get("format") != BUNDLE_FORMAT
                or manifest.get("version") != BUNDLE_VERSION
                or not isinstance(manifest.get("checksums"), dict)
            ):
                raise WorkspaceError("备份包格式或版本不受支持。")
            checksums = manifest["checksums"]
            members: dict[str, bytes] = {}
            for name, expected_hash in checksums.items():
                if name not in ALLOWED_MEMBERS or name == "manifest.json" or name not in names:
                    raise WorkspaceError("备份包缺少必要文件或清单无效。")
                if not isinstance(expected_hash, str):
                    raise WorkspaceError("备份包校验摘要无效。")
                payload = archive.read(name)
                if len(payload) > MAX_MEMBER_BYTES:
                    raise WorkspaceError("备份包内文件超出大小限制。")
                if not compare_digest(_sha256_bytes(payload), expected_hash):
                    raise WorkspaceError(f"备份包校验失败（{name} 已损坏），原数据已保留。")
                members[name] = payload
            if "workspace.json" not in members:
                raise WorkspaceError("备份包缺少工作区数据。")
            return manifest, members
    except (zipfile.BadZipFile, UnicodeError, ValueError, OSError) as error:
        if isinstance(error, WorkspaceError):
            raise
        raise WorkspaceError("无法读取备份压缩包，文件可能已损坏。") from error


def inspect_full_backup(source: Path) -> dict:
    """校验整包备份完整性并返回摘要（是否含保险库、导出时间等）。"""
    manifest, members = _read_verified_archive(source)
    return {
        "created_at": str(manifest.get("created_at", "")),
        "platform": str(manifest.get("platform", "")),
        "has_vault": "vault.dfvault" in members,
        "has_snippets": "snippets.json" in members,
        "has_stickies": "sticky_notes.json" in members,
        "has_settings": "settings.json" in members,
    }


def restore_full_backup(
    paths: AppPaths,
    source: Path,
    *,
    vault_password: str | None = None,
) -> dict:
    """校验并恢复整包备份；恢复前先自动保存当前全量恢复点。"""
    resolved = _check_destination(paths, source)
    _manifest, members = _read_verified_archive(resolved)

    # 先验证保险库密码（若包内含保险库且用户提供了密码），密码不对立即中止，不动任何现有数据
    restore_vault = "vault.dfvault" in members and bool(vault_password)
    vault_store = VaultStore(paths.vault, paths.backups)

    with TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        tmp_ws = tmp_dir / "workspace.json"
        tmp_ws.write_bytes(members["workspace.json"])
        tmp_vault = tmp_dir / "vault.dfvault"
        if restore_vault:
            tmp_vault.write_bytes(members["vault.dfvault"])
            # 提前用主密码验证密文可读性，防止工作区已替换但密码错了一半失败
            from app.security.vault_store import _unlock
            check = _unlock(members["vault.dfvault"], vault_password)
            check.forget()

        # 恢复前先生成一份当前状态的整包恢复点
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        recovery_zip = paths.backups / f"整包恢复点-{stamp}-{uuid4().hex[:6]}.zip"
        export_full_backup(paths, recovery_zip)

        # 1) 恢复普通工作区
        workspace_transfer(paths.workspace, paths.backups, "restore", tmp_ws)

        # 2) 恢复常用语（校验 JSON 结构）
        if "snippets.json" in members:
            parsed = json.loads(members["snippets.json"].decode("utf-8"))
            if isinstance(parsed, dict):
                _atomic_bytes(paths.snippets, members["snippets.json"], private=True)

        # 3) 恢复桌面便利贴布局
        if "sticky_notes.json" in members:
            parsed = json.loads(members["sticky_notes.json"].decode("utf-8"))
            if isinstance(parsed, list):
                _atomic_bytes(paths.stickies, members["sticky_notes.json"])

        # 4) 合并可移植外观与桌宠偏好（保留当前电脑的快捷键、自启、窗口位置与保护名单）
        settings_updated = False
        if "settings.json" in members:
            incoming = json.loads(members["settings.json"].decode("utf-8"))
            if isinstance(incoming, dict):
                current_doc = {}
                if paths.settings.is_file():
                    try:
                        loaded = json.loads(paths.settings.read_text(encoding="utf-8"))
                        if isinstance(loaded, dict):
                            current_doc = loaded
                    except (OSError, UnicodeError, ValueError):
                        pass
                for key in _PORTABLE_SETTING_KEYS:
                    if key in incoming:
                        current_doc[key] = incoming[key]
                _atomic_bytes(
                    paths.settings,
                    (json.dumps(current_doc, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
                )
                settings_updated = True

        # 5) 恢复加密保险库（沿用 VaultStore.restore 刷新盐值并清理旧设备 PIN/指纹绑定）
        vault_restored = False
        if restore_vault:
            vault_store.restore(tmp_vault, vault_password)
            vault_restored = True

    return {
        "recovery": recovery_zip,
        "vault_restored": vault_restored,
        "vault_skipped": "vault.dfvault" in members and not restore_vault,
        "settings_updated": settings_updated,
    }
