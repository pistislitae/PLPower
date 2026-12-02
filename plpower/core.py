"""Logika sistem PLPower.

Modul ini hanya memakai pustaka standar Python agar perintah status dan CLI
tetap dapat berjalan tanpa memuat GTK atau membuka koneksi ke display.
"""

from __future__ import annotations

import glob
import os
import shutil
import subprocess
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Sequence

from . import APP_ID, APP_NAME, __version__

if TYPE_CHECKING:
    from .sandbox import DBusPowerBackend

DEFAULT_SYSFS = Path("/sys")
HELPER_PATH = Path("/usr/local/libexec/plpower-power-helper")


class PowerMode(str, Enum):
    """Mode daya yang ditampilkan ke pengguna."""

    POWER_SAVER = "hemat"
    BALANCED = "normal"
    PERFORMANCE = "performa"


MODE_LABELS = {
    PowerMode.POWER_SAVER: "Hemat Daya",
    PowerMode.BALANCED: "Seimbang",
    PowerMode.PERFORMANCE: "Performa",
}


@dataclass(frozen=True)
class OperationResult:
    """Hasil operasi yang dapat ditampilkan ke pengguna."""

    success: bool
    message: str


@dataclass(frozen=True)
class BatteryStatus:
    present: bool = False
    name: str | None = None
    capacity: int | None = None
    status: str = "Unknown"
    cycle_count: int | None = None


@dataclass(frozen=True)
class ConservationStatus:
    error: str | None = None
    supported: bool = False
    kind: str | None = None
    path: str | None = None
    enabled: bool | None = None
    limit: int | None = None


@dataclass(frozen=True)
class SystemStatus:
    backend: str | None
    mode: PowerMode | None
    battery: BatteryStatus
    cpu_temp_c: float | None
    conservation: ConservationStatus

    def to_dict(self) -> dict[str, object]:
        return {
            "application": APP_NAME,
            "application_id": APP_ID,
            "version": __version__,
            "backend": self.backend,
            "mode": self.mode.value if self.mode else None,
            "mode_label": MODE_LABELS[self.mode] if self.mode else None,
            "cpu_temp_c": self.cpu_temp_c,
            "battery": {
                "present": self.battery.present,
                "name": self.battery.name,
                "capacity": self.battery.capacity,
                "status": self.battery.status,
                "cycle_count": self.battery.cycle_count,
            },
            "conservation": {
                "error": self.conservation.error,
                "supported": self.conservation.supported,
                "kind": self.conservation.kind,
                "path": self.conservation.path,
                "enabled": self.conservation.enabled,
                "limit": self.conservation.limit,
            },
        }


Runner = Callable[[Sequence[str], int], subprocess.CompletedProcess[str]]
Which = Callable[[str], str | None]


def run_command(args: Sequence[str], timeout: int = 10) -> subprocess.CompletedProcess[str]:
    """Jalankan perintah tanpa shell dan ubah kegagalan OS menjadi hasil biasa."""

    try:
        return subprocess.run(
            list(args),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return subprocess.CompletedProcess(list(args), 127, "", str(exc))


def _command_error(result: subprocess.CompletedProcess[str], fallback: str) -> str:
    detail = (result.stderr or result.stdout or "").strip()
    return detail or fallback


class PowerProfilesCtlBackend:
    """Backend untuk power-profiles-daemon."""

    name = "power-profiles-daemon"

    def __init__(self, executable: str, runner: Runner = run_command) -> None:
        self.executable = executable
        self._runner = runner

    def is_available(self) -> bool:
        result = self._runner([self.executable, "get"], 5)
        return result.returncode == 0 and result.stdout.strip() in {
            "power-saver",
            "balanced",
            "performance",
        }

    def get_mode(self) -> PowerMode | None:
        result = self._runner([self.executable, "get"], 5)
        if result.returncode != 0:
            return None
        return {
            "power-saver": PowerMode.POWER_SAVER,
            "balanced": PowerMode.BALANCED,
            "performance": PowerMode.PERFORMANCE,
        }.get(result.stdout.strip())

    def set_mode(self, mode: PowerMode) -> OperationResult:
        profile = {
            PowerMode.POWER_SAVER: "power-saver",
            PowerMode.BALANCED: "balanced",
            PowerMode.PERFORMANCE: "performance",
        }[mode]
        result = self._runner([self.executable, "set", profile], 10)
        if result.returncode != 0:
            return OperationResult(
                False,
                _command_error(result, "power-profiles-daemon menolak perubahan profil."),
            )
        if self.get_mode() != mode:
            return OperationResult(False, "Backend tidak mengonfirmasi profil yang diminta.")
        return OperationResult(True, f"Profil daya diubah ke {MODE_LABELS[mode]}.")


class TunedBackend:
    """Backend untuk TuneD yang umum dipakai Fedora/RHEL."""

    name = "tuned"

    def __init__(self, executable: str, runner: Runner = run_command) -> None:
        self.executable = executable
        self._runner = runner

    def is_available(self) -> bool:
        result = self._runner([self.executable, "active"], 5)
        return result.returncode == 0

    def get_mode(self) -> PowerMode | None:
        result = self._runner([self.executable, "active"], 5)
        if result.returncode != 0:
            return None
        output = result.stdout.strip().lower()
        if not output:
            return None
        if "powersave" in output or "power-saver" in output:
            return PowerMode.POWER_SAVER
        if any(
            name in output
            for name in (
                "throughput-performance",
                "latency-performance",
                "accelerator-performance",
            )
        ):
            return PowerMode.PERFORMANCE
        if "balanced" in output:
            return PowerMode.BALANCED
        return None

    def set_mode(self, mode: PowerMode) -> OperationResult:
        profile = {
            PowerMode.POWER_SAVER: "powersave",
            PowerMode.BALANCED: "balanced",
            PowerMode.PERFORMANCE: "throughput-performance",
        }[mode]
        result = self._runner([self.executable, "profile", profile], 15)
        if result.returncode != 0:
            return OperationResult(
                False,
                _command_error(result, "TuneD menolak perubahan profil."),
            )
        if self.get_mode() != mode:
            return OperationResult(False, "Backend tidak mengonfirmasi profil yang diminta.")
        return OperationResult(True, f"Profil daya diubah ke {MODE_LABELS[mode]}.")


class PowerManager:
    """Pilih backend daya yang benar-benar dapat digunakan."""

    def __init__(
        self,
        which: Which = shutil.which,
        runner: Runner = run_command,
        prefer: str | None = None,
    ) -> None:
        self._which = which
        self._runner = runner
        self._prefer = prefer
        self.backend: PowerProfilesCtlBackend | TunedBackend | DBusPowerBackend | None = None
        self._detect()
        if os.environ.get("FLATPAK_ID") == APP_ID:
            from .sandbox import DBusPowerBackend

            remote = DBusPowerBackend()
            self.backend = remote if remote.name else None

    def _detect(self) -> None:
        ppd_path = self._which("powerprofilesctl")
        tuned_path = self._which("tuned-adm")

        ppd = PowerProfilesCtlBackend(ppd_path, self._runner) if ppd_path else None
        tuned = TunedBackend(tuned_path, self._runner) if tuned_path else None

        candidates: list[PowerProfilesCtlBackend | TunedBackend] = []
        if self._prefer == "tuned":
            candidates = [backend for backend in (tuned, ppd) if backend]
        else:
            candidates = [backend for backend in (ppd, tuned) if backend]

        for candidate in candidates:
            if candidate.is_available():
                self.backend = candidate
                return

        # Binary terpasang tidak berarti daemon dapat dihubungi.
        self.backend = None

    @property
    def backend_name(self) -> str | None:
        return self.backend.name if self.backend else None

    def get_mode(self) -> PowerMode | None:
        return self.backend.get_mode() if self.backend else None

    def set_mode(self, mode: PowerMode) -> OperationResult:
        if not self.backend:
            return OperationResult(
                False,
                "Backend daya tidak ditemukan. Pasang power-profiles-daemon "
                "atau tuned terlebih dahulu.",
            )
        return self.backend.set_mode(mode)


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return None


def _read_int(path: Path) -> int | None:
    value = _read_text(path)
    if value is None:
        return None
    try:
        return int(value)
    except ValueError:
        return None


def _battery_directories(sysfs_root: Path) -> list[Path]:
    power_supply = sysfs_root / "class" / "power_supply"
    try:
        entries = sorted(power_supply.iterdir())
    except OSError:
        return []

    batteries: list[Path] = []
    for entry in entries:
        if not entry.is_dir():
            continue
        supply_type = _read_text(entry / "type")
        if supply_type == "Battery" or entry.name.startswith("BAT"):
            batteries.append(entry)
    return batteries


def read_battery(sysfs_root: Path = DEFAULT_SYSFS) -> BatteryStatus:
    """Baca baterai pertama yang menyediakan informasi standar ACPI."""

    for battery_dir in _battery_directories(sysfs_root):
        if _read_int(battery_dir / "present") == 0:
            continue
        capacity = _read_int(battery_dir / "capacity")
        if capacity is not None:
            capacity = max(0, min(100, capacity))
        status = _read_text(battery_dir / "status") or "Unknown"
        return BatteryStatus(
            present=True,
            name=battery_dir.name,
            capacity=capacity,
            status=status,
            cycle_count=_read_int(battery_dir / "cycle_count"),
        )
    return BatteryStatus()


def read_cpu_temperature(sysfs_root: Path = DEFAULT_SYSFS) -> float | None:
    """Cari sensor CPU yang umum tanpa menganggap sensor NVMe sebagai CPU."""

    hwmon_paths = [Path(path) for path in glob.glob(str(sysfs_root / "class" / "hwmon" / "hwmon*"))]
    priority = {
        "coretemp": 0,
        "k10temp": 0,
        "zenpower": 0,
        "cpu_thermal": 1,
        "soc_thermal": 2,
        "acpitz": 3,
    }
    candidates: list[tuple[int, str, Path]] = []

    for hwmon in hwmon_paths:
        name = _read_text(hwmon / "name")
        if not name or name not in priority:
            continue
        inputs = sorted(hwmon.glob("temp*_input"))
        for temp_input in inputs:
            candidates.append((priority[name], name, temp_input))

    for _, _, temp_input in sorted(candidates, key=lambda item: (item[0], item[1], str(item[2]))):
        raw_value = _read_int(temp_input)
        if raw_value is None:
            continue
        celsius = raw_value / 1000.0
        if -20.0 <= celsius <= 150.0:
            return round(celsius, 1)
    return None


def _find_conservation_path(sysfs_root: Path) -> Path | None:
    patterns = [
        sysfs_root / "bus" / "platform" / "drivers" / "ideapad_acpi" / "VPC*" / "conservation_mode",
        sysfs_root
        / "bus"
        / "platform"
        / "drivers"
        / "ideapad_acpi"
        / "VPC2004:00"
        / "conservation_mode",
    ]
    for pattern in patterns:
        for match in sorted(glob.glob(str(pattern))):
            path = Path(match)
            if path.is_file():
                return path
    return None


def _find_threshold_path(sysfs_root: Path) -> Path | None:
    pattern = sysfs_root / "class" / "power_supply" / "*" / "charge_control_end_threshold"
    for match in sorted(glob.glob(str(pattern))):
        path = Path(match)
        if path.is_file():
            return path
    return None


def read_conservation(sysfs_root: Path = DEFAULT_SYSFS) -> ConservationStatus:
    conservation_path = _find_conservation_path(sysfs_root)
    if conservation_path:
        raw_value = _read_text(conservation_path)
        enabled = raw_value == "1" if raw_value in {"0", "1"} else None
        return ConservationStatus(
            supported=True,
            kind="conservation",
            path=str(conservation_path),
            enabled=enabled,
            limit=60 if enabled else 100 if enabled is False else None,
        )

    threshold_path = _find_threshold_path(sysfs_root)
    if threshold_path:
        limit = _read_int(threshold_path)
        return ConservationStatus(
            supported=True,
            kind="threshold",
            path=str(threshold_path),
            enabled=limit < 100 if limit is not None and 0 <= limit <= 100 else None,
            limit=limit if limit is not None and 0 <= limit <= 100 else None,
        )

    return ConservationStatus()


class ConservationController:
    """Ubah batas cas melalui sysfs atau helper Polkit dengan aksi tetap."""

    def __init__(
        self,
        sysfs_root: Path = DEFAULT_SYSFS,
        helper_path: Path = HELPER_PATH,
        runner: Runner = run_command,
        which: Which = shutil.which,
    ) -> None:
        self.sysfs_root = sysfs_root
        self.helper_path = helper_path
        self._runner = runner
        self._which = which

    def status(self) -> ConservationStatus:
        if os.environ.get("FLATPAK_ID") == APP_ID:
            from .sandbox import HostController

            return HostController().status()
        return read_conservation(self.sysfs_root)

    def set_limit(self, limit: int) -> OperationResult:
        if os.environ.get("FLATPAK_ID") == APP_ID:
            from .sandbox import HostController

            return HostController().set_limit(limit)
        if limit not in (60, 100):
            return OperationResult(False, "Batas cas hanya boleh 60 atau 100 persen.")

        status = self.status()
        if not status.supported or not status.path:
            return OperationResult(
                False,
                "Kontrol batas cas tidak didukung oleh firmware/kernel perangkat ini.",
            )

        path = Path(status.path)
        if status.kind == "conservation":
            desired_value = "1" if limit == 60 else "0"
            helper_action = f"conservation-{limit}"
        else:
            desired_value = str(limit)
            helper_action = f"threshold-{limit}"

        direct_error: str | None = None
        if os.geteuid() == 0 or os.access(path, os.W_OK):
            try:
                path.write_text(f"{desired_value}\n", encoding="utf-8")
            except OSError as exc:
                direct_error = str(exc)
            else:
                return self._verify(limit)

        pkexec = self._which("pkexec")
        if self.helper_path.is_file() and pkexec:
            result = self._runner([pkexec, str(self.helper_path), helper_action], 30)
            if result.returncode == 0:
                return self._verify(limit)
            return OperationResult(
                False,
                _command_error(
                    result,
                    "Otorisasi Polkit ditolak atau helper gagal menulis ke sysfs.",
                ),
            )

        detail = f" Penyebab akses langsung: {direct_error}" if direct_error else ""
        return OperationResult(
            False,
            "Izin mengubah batas cas belum tersedia. Jalankan installer dengan "
            f"--with-system untuk memasang helper Polkit.{detail}",
        )

    def _verify(self, limit: int) -> OperationResult:
        current = self.status()
        if current.kind == "conservation":
            actual_limit = (
                60 if current.enabled is True else 100 if current.enabled is False else None
            )
        else:
            actual_limit = current.limit

        if actual_limit != limit:
            return OperationResult(
                False,
                f"Perintah ditulis, tetapi perangkat melaporkan batas {actual_limit or 'tidak diketahui'}%.",
            )
        return OperationResult(
            True,
            f"Batas pengisian baterai diatur ke {'sekitar ' if current.kind == 'conservation' else ''}{limit}%.",
        )


def collect_status(
    sysfs_root: Path = DEFAULT_SYSFS,
    manager: PowerManager | None = None,
) -> SystemStatus:
    if os.environ.get("FLATPAK_ID") == APP_ID:
        from .sandbox import sandbox_status

        return sandbox_status(manager)
    power_manager = manager or PowerManager()
    return SystemStatus(
        backend=power_manager.backend_name,
        mode=power_manager.get_mode(),
        battery=read_battery(sysfs_root),
        cpu_temp_c=read_cpu_temperature(sysfs_root),
        conservation=read_conservation(sysfs_root),
    )
