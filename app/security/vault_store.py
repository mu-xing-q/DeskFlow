from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import NamedTemporaryFile
from uuid import uuid4

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id

from app.security.mac_biometrics import authenticate_touch_id, can_use_touch_id
from app.security.vault_records import VaultError, empty_vault, validate_state

if sys.platform == "win32":
    import pywintypes
    import win32crypt


# This format version fixes the KDF parameters and identifies the authenticated header.
MAGIC = b"DeskFlowVault\x00\x01"
SALT_SIZE = 16
NONCE_SIZE = 12
MAX_DATA = 8 * 1024 * 1024
MAX_BLOB = MAX_DATA + len(MAGIC) + SALT_SIZE + NONCE_SIZE + 16
PIN_MAGIC = b"DeskFlowDevicePin\x00\x01"
PIN_MAGIC_MAC = b"DeskFlowMacPin\x00\x00\x00\x00\x01"
BIO_MAGIC_MAC = b"DeskFlowMacBio\x00\x00\x00\x00\x01"
DPAPI_NO_PROMPTS = 0x1
KEYCHAIN_SERVICE = "DeskFlow.DevicePin"
KEYCHAIN_BIO_SERVICE = "DeskFlow.TouchID"
MASTER_MIN_LENGTH = 4
MASTER_MAX_LENGTH = 64


def _keychain_account(vault_path: Path) -> str:
    return sha256(str(vault_path.resolve()).encode("utf-8")).hexdigest()[:32]


def _keychain_store_secret(account: str, secret: bytes, *, service: str = KEYCHAIN_SERVICE) -> None:
    """通过 security -i 的标准输入写入登录钥匙串，避免密钥暴露在进程命令行参数中。"""
    hex_secret = secret.hex()
    cmd = f'add-generic-password -U -s "{service}" -a "{account}" -w "{hex_secret}"\n'
    result = subprocess.run(
        ["/usr/bin/security", "-i"],
        input=cmd,
        text=True,
        capture_output=True,
        timeout=10,
    )
    if result.returncode != 0:
        raise VaultError("macOS 钥匙串无法保存此设备的解锁密钥。")


def _keychain_read_secret(account: str, *, service: str = KEYCHAIN_SERVICE) -> bytes | None:
    result = subprocess.run(
        ["/usr/bin/security", "find-generic-password", "-s", service, "-a", account, "-w"],
        text=True,
        capture_output=True,
        timeout=10,
    )
    if result.returncode != 0:
        return None
    raw = result.stdout.strip()
    try:
        secret = bytes.fromhex(raw)
    except ValueError:
        return None
    return secret if len(secret) == 32 else None


def _keychain_delete_secret(account: str, *, service: str = KEYCHAIN_SERVICE) -> None:
    try:
        subprocess.run(
            ["/usr/bin/security", "delete-generic-password", "-s", service, "-a", account],
            capture_output=True,
            timeout=10,
        )
    except OSError:
        pass


def _wrap_key_with_entropy(device_secret: bytes, entropy: bytes) -> bytes:
    return sha256(b"DeskFlowMacPinWrap\x00\x01" + device_secret + entropy).digest()


@dataclass(repr=False)
class OpenVault:
    key: bytes = field(repr=False)
    envelope: bytes = field(repr=False)
    data: dict = field(repr=False)

    def forget(self):
        self.key = b""
        self.data.clear()


def require_password(password):
    if not MASTER_MIN_LENGTH <= len(password) <= MASTER_MAX_LENGTH:
        raise VaultError(f"主密码长度需要为 {MASTER_MIN_LENGTH}–{MASTER_MAX_LENGTH} 位。")


def require_pin(pin):
    if len(pin) != 4 or not pin.isascii() or not pin.isdigit():
        raise VaultError("本机 PIN 需要为四位数字。")


def _derive(password, salt):
    if not 1 <= len(password) <= 256:
        raise VaultError("请输入有效的主密码。")
    return Argon2id(salt=salt, length=32, iterations=3, lanes=4, memory_cost=65_536).derive(password.encode("utf-8"))


def _parse(blob):
    limit = len(MAGIC) + SALT_SIZE + NONCE_SIZE
    if not isinstance(blob, bytes) or not limit + 16 <= len(blob) <= MAX_BLOB or not blob.startswith(MAGIC):
        raise VaultError("保险库格式无效或版本不受支持。")
    aad = blob[:len(MAGIC) + SALT_SIZE]
    salt = aad[len(MAGIC):]
    nonce = blob[len(aad):limit]
    return aad, salt, nonce, blob[limit:]


def _seal(key, salt, records, previous_nonce=None):
    try:
        plaintext = json.dumps(validate_state(records), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    except (ValueError, UnicodeError, TypeError, RecursionError) as error:
        raise VaultError("保险库包含无法保存的文本。") from error
    if len(plaintext) > MAX_DATA:
        raise VaultError("保险库已达到 8 MiB 的内容上限。")
    aad = MAGIC + salt
    nonce = os.urandom(NONCE_SIZE)
    while nonce == previous_nonce:
        nonce = os.urandom(NONCE_SIZE)
    return aad + nonce + AESGCM(key).encrypt(nonce, plaintext, aad)


def _unlock(blob, password):
    _, salt, _, _ = _parse(blob)
    return _open_with_key(blob, _derive(password, salt))


def _open_with_key(blob, key):
    aad, _, nonce, ciphertext = _parse(blob)
    try:
        plain = AESGCM(key).decrypt(nonce, ciphertext, aad)
        records = validate_state(json.loads(plain))
    except InvalidTag as error:
        raise VaultError("主密码不正确，或保险库内容已损坏。") from error
    except (ValueError, UnicodeError, TypeError, RecursionError, OverflowError) as error:
        raise VaultError("保险库内容已损坏。") from error
    return OpenVault(key, blob, records)


def _fresh(password, state):
    require_password(password)
    salt = os.urandom(SALT_SIZE)
    key = _derive(password, salt)
    return OpenVault(key, _seal(key, salt, state), state)


@contextmanager
def _connect(path, *, readonly=False):
    resource = path.resolve().as_uri() + ("?mode=ro" if readonly else "?mode=rwc")
    connection = sqlite3.connect(resource, uri=True, timeout=0.35)
    try:
        connection.execute("PRAGMA trusted_schema=OFF")
        with connection:
            yield connection
        if not readonly and os.name == "posix" and path.exists():
            try:
                os.chmod(path, 0o600)
            except OSError:
                pass
    finally:
        connection.close()


def _current(db):
    if db.execute("PRAGMA user_version").fetchone() != (1,):
        raise VaultError("保险库数据库版本不受支持。")
    row = db.execute("SELECT envelope FROM vault_payload WHERE id=1").fetchone()
    if row is None:
        raise VaultError("无法读取保险库数据。")
    return row[0]


def _atomic_write(path, payload):
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            if os.name == "posix":
                os.chmod(temporary, 0o600)
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


class VaultStore:
    def __init__(self, path: Path, backups: Path):
        self.path = path
        self.backups = backups
        self.pin_file = path.with_suffix(".device-pin")

    def available(self):
        try:
            return self.path.stat().st_size > 0
        except FileNotFoundError:
            return False
        except OSError:
            return True

    def encrypted(self):
        if not self.available():
            return None
        with _connect(self.path, readonly=True) as db:
            return _current(db)

    def _replace(self, expected, replacement, *, recover=False):
        with _connect(self.path) as db:
            db.execute("BEGIN IMMEDIATE")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if expected is None and version == 0:
                db.execute(
                    "CREATE TABLE vault_payload (id INTEGER PRIMARY KEY CHECK(id=1), envelope BLOB NOT NULL)"
                )
                db.execute("INSERT INTO vault_payload(id,envelope) VALUES (1,?)", (replacement,))
                db.execute("PRAGMA user_version=1")
                return None
            actual = _current(db)
            if actual != expected:
                raise VaultError("保险库已被其他窗口修改，请重新解锁后再操作。")
            saved = None
            if recover:
                name = f"保险库恢复点-{datetime.now():%Y%m%d-%H%M%S}-{uuid4().hex[:8]}.dfvault"
                saved = self.backups / name
                _parse(actual)
                _atomic_write(saved, actual)
            db.execute("UPDATE vault_payload SET envelope=? WHERE id=1", (replacement,))
            return saved

    def initialize(self, password):
        if self.available():
            raise VaultError("保险库已存在，请解锁。")
        session = _fresh(password, empty_vault())
        self._replace(None, session.envelope)
        return session

    def unlock(self, password):
        blob = self.encrypted()
        if blob is None:
            raise VaultError("请先初始化保险库。")
        return _unlock(blob, password)

    def save(self, session, data):
        if not session.key:
            raise VaultError("请先解锁保险库。")
        _, salt, nonce, _ = _parse(session.envelope)
        replacement = _seal(session.key, salt, data, nonce)
        self._replace(session.envelope, replacement)
        session.envelope = replacement
        session.data = data

    def change_password(self, expected, old, new):
        if self.encrypted() != expected:
            raise VaultError("保险库已被其他窗口修改，请重新解锁后再操作。")
        state = _unlock(expected, old)
        try:
            replacement = _fresh(new, state.data)
            try:
                self._replace(expected, replacement.envelope)
                self._remove_pin_after_change()
            finally:
                replacement.forget()
        finally:
            state.forget()

    def has_local_pin(self):
        return self.pin_file.is_file()

    def set_local_pin(self, expected, master, pin):
        require_pin(pin)
        if self.encrypted() != expected:
            raise VaultError("保险库已变化，请重新解锁。")
        session = _unlock(expected, master)
        try:
            _, vault_salt, _, _ = _parse(expected)
            salt = os.urandom(SALT_SIZE)
            entropy = _derive(pin, salt)
            if sys.platform == "win32":
                protected = win32crypt.CryptProtectData(
                    session.key, "DeskFlow device unlock", entropy, None, None, DPAPI_NO_PROMPTS,
                )
                payload = PIN_MAGIC + vault_salt + salt + protected
            elif sys.platform == "darwin":
                # 随机设备密钥存于 macOS 登录钥匙串，结合 Argon2id 派生的 PIN 熵做 AES-256-GCM 认证包装
                device_secret = os.urandom(32)
                account = _keychain_account(self.path)
                _keychain_store_secret(account, device_secret)
                aad = PIN_MAGIC_MAC + vault_salt + salt
                nonce = os.urandom(NONCE_SIZE)
                wrap_key = _wrap_key_with_entropy(device_secret, entropy)
                sealed = AESGCM(wrap_key).encrypt(nonce, session.key, aad)
                payload = aad + nonce + sealed
            else:
                raise VaultError("当前操作系统暂不支持本机 PIN 保护。")

            if self.encrypted() != expected:
                if sys.platform == "darwin":
                    _keychain_delete_secret(_keychain_account(self.path))
                raise VaultError("保险库已变化，请重新解锁。")
            _atomic_write(self.pin_file, payload)
        except Exception as error:
            if sys.platform == "win32" and isinstance(error, pywintypes.error):
                raise VaultError("Windows 无法保护此设备的解锁信息。") from error
            if isinstance(error, VaultError):
                raise
            raise VaultError("系统无法保护此设备的解锁信息。") from error
        finally:
            session.forget()

    def unlock_local(self, pin):
        require_pin(pin)
        if not self.has_local_pin():
            raise VaultError("此设备还未设置本机 PIN。")
        blob = self.encrypted()
        if blob is None:
            raise VaultError("请先初始化保险库。")
        with self.pin_file.open("rb") as stream:
            binding = stream.read(4097)
        _, vault_salt, _, _ = _parse(blob)

        if sys.platform == "win32":
            header = len(PIN_MAGIC)
            offset = header + SALT_SIZE * 2
            if not (
                offset < len(binding) <= 4096 and binding.startswith(PIN_MAGIC)
                and binding[header:header + SALT_SIZE] == vault_salt
            ):
                raise VaultError("本机 PIN 已失效，请用主密码解锁后重新设置。")
            entropy = _derive(pin, binding[header + SALT_SIZE:offset])
            try:
                _, key = win32crypt.CryptUnprotectData(binding[offset:], entropy, None, None, DPAPI_NO_PROMPTS)
            except pywintypes.error:
                raise VaultError("PIN 不正确，或当前 Windows 账户无法解锁。") from None
        elif sys.platform == "darwin":
            header = len(PIN_MAGIC_MAC)
            aad_end = header + SALT_SIZE * 2
            nonce_end = aad_end + NONCE_SIZE
            if not (
                nonce_end + 16 < len(binding) <= 4096 and binding.startswith(PIN_MAGIC_MAC)
                and binding[header:header + SALT_SIZE] == vault_salt
            ):
                raise VaultError("本机 PIN 已失效，请用主密码解锁后重新设置。")
            device_secret = _keychain_read_secret(_keychain_account(self.path))
            if device_secret is None:
                raise VaultError("找不到钥匙串中的设备解锁密钥，请用主密码解锁后重新设置。")
            entropy = _derive(pin, binding[header + SALT_SIZE:aad_end])
            wrap_key = _wrap_key_with_entropy(device_secret, entropy)
            try:
                key = AESGCM(wrap_key).decrypt(
                    binding[aad_end:nonce_end], binding[nonce_end:], binding[:aad_end],
                )
            except InvalidTag:
                raise VaultError("PIN 不正确，或当前 macOS 账户无法解锁。") from None
        else:
            raise VaultError("当前操作系统暂不支持本机 PIN 保护。")

        if len(key) != 32:
            raise VaultError("本机解锁信息无效，请使用主密码。")
        return _open_with_key(blob, key)

    @property
    def bio_file(self) -> Path:
        return self.path.with_name("vault.biometric")

    def supports_touch_id(self) -> bool:
        return can_use_touch_id()

    def has_touch_id(self) -> bool:
        return sys.platform == "darwin" and self.bio_file.is_file()

    def set_touch_id(self, expected, master):
        if sys.platform != "darwin" or not can_use_touch_id():
            raise VaultError("当前设备暂不支持 Touch ID 指纹解锁。")
        if self.encrypted() != expected:
            raise VaultError("保险库已变化，请重新解锁。")
        session = _unlock(expected, master)
        try:
            _, vault_salt, _, _ = _parse(expected)
            salt = os.urandom(SALT_SIZE)
            device_secret = os.urandom(32)
            account = _keychain_account(self.path)
            _keychain_store_secret(account, device_secret, service=KEYCHAIN_BIO_SERVICE)
            aad = BIO_MAGIC_MAC + vault_salt + salt
            nonce = os.urandom(NONCE_SIZE)
            wrap_key = sha256(b"DeskFlowMacBioWrap\x00\x01" + device_secret + salt).digest()
            sealed = AESGCM(wrap_key).encrypt(nonce, session.key, aad)
            if self.encrypted() != expected:
                _keychain_delete_secret(account, service=KEYCHAIN_BIO_SERVICE)
                raise VaultError("保险库已变化，请重新解锁。")
            _atomic_write(self.bio_file, aad + nonce + sealed)
        finally:
            session.forget()

    def unlock_touch_id(self):
        if not self.has_touch_id():
            raise VaultError("尚未开启 Touch ID 指纹解锁。")
        blob = self.encrypted()
        if blob is None:
            raise VaultError("请先设置保险库主密码。")
        with self.bio_file.open("rb") as stream:
            binding = stream.read(4097)
        _, vault_salt, _, _ = _parse(blob)
        header = len(BIO_MAGIC_MAC)
        aad_end = header + SALT_SIZE * 2
        nonce_end = aad_end + NONCE_SIZE
        if not (
            nonce_end + 16 < len(binding) <= 4096
            and binding.startswith(BIO_MAGIC_MAC)
            and binding[header:header + SALT_SIZE] == vault_salt
        ):
            raise VaultError("Touch ID 绑定已失效，请用主密码解锁后重新开启。")
        ok, reason = authenticate_touch_id("解锁 DeskFlow 个人保险库")
        if not ok:
            raise VaultError(reason)
        device_secret = _keychain_read_secret(_keychain_account(self.path), service=KEYCHAIN_BIO_SERVICE)
        if device_secret is None:
            raise VaultError("找不到钥匙串中的指纹解锁密钥，请用主密码解锁后重新开启。")
        salt = binding[header + SALT_SIZE:aad_end]
        wrap_key = sha256(b"DeskFlowMacBioWrap\x00\x01" + device_secret + salt).digest()
        try:
            key = AESGCM(wrap_key).decrypt(binding[aad_end:nonce_end], binding[nonce_end:], binding[:aad_end])
        except InvalidTag:
            raise VaultError("Touch ID 解锁校验失败，请改用主密码。") from None
        if len(key) != 32:
            raise VaultError("Touch ID 解锁信息无效，请改用主密码。")
        return _open_with_key(blob, key)

    def remove_touch_id(self):
        self.bio_file.unlink(missing_ok=True)
        if sys.platform == "darwin":
            _keychain_delete_secret(_keychain_account(self.path), service=KEYCHAIN_BIO_SERVICE)

    def remove_local_pin(self):
        self.pin_file.unlink(missing_ok=True)
        if sys.platform == "darwin":
            _keychain_delete_secret(_keychain_account(self.path))

    def _remove_pin_after_change(self):
        try:
            self.remove_local_pin()
            self.remove_touch_id()
        except OSError:
            # 更换主密码或恢复后盐值已刷新，旧绑定文件自然失效
            pass

    def _transfer_path(self, path):
        path = path.resolve()
        root = self.path.resolve().parent.parent
        if path.is_relative_to(root) and not path.is_relative_to(self.backups.resolve()):
            raise VaultError("请选择备份目录，或应用数据目录之外的位置。")
        if path.suffix.casefold() != ".dfvault":
            raise VaultError("保险库备份需要使用 .dfvault 文件。")
        return path

    def export(self, expected, destination):
        if self.encrypted() != expected:
            raise VaultError("保险库已被其他窗口修改，请重新解锁后再操作。")
        _parse(expected)
        _atomic_write(self._transfer_path(destination), expected)

    def restore(self, source, password):
        with self._transfer_path(source).open("rb") as stream:
            replacement = stream.read(MAX_BLOB + 1)
        current = self.encrypted()
        verified = _unlock(replacement, password)
        try:
            # 恢复时重新生成盐值，避免旧设备 PIN 绑定被复用
            salt = os.urandom(SALT_SIZE)
            refreshed = _seal(_derive(password, salt), salt, verified.data)
            saved = self._replace(current, refreshed, recover=current is not None)
            self._remove_pin_after_change()
            return saved
        finally:
            verified.forget()
