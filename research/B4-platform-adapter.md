# Research Briefs — B4: Platform-Adapter Unknowns

These briefs resolve the five open platform-adapter (DD-11) unknowns that gate cross-OS portability (NFR-12), each grounded in `SPEC.md` and framed against concrete macOS/Linux/Windows APIs so the `Platform` interface's contract per OS is either confirmed or documented as a catalog fallback.

---

### Q-21 — birthtime SETTING mechanism per OS
**Type:** R · **Gates:** M3 · **Depends on:** none

**Question.** For each supported OS, what is the exact, confirmed API by which the adapter *sets* a file's creation time (birthtime) on the destination filesystem — and what timestamp granularity is achievable — so that `apply`/the watcher can satisfy FR-P7's "creation time = earliest creation time observed across all sightings"? Reading birthtime at scan time (FR-S1) is already covered; setting it on write is the open part.

**Why it matters.** FR-P7 makes birthtime restoration a **[M]** requirement "wherever the filesystem is capable," and G-5 states outright that setting creation time "works on macOS/APFS and Windows/NTFS but not most Linux filesystems." If the adapter's set-birthtime method is wrong or silently no-ops, the archive's human-sensible time ordering (G-3, G-5) degrades and the earliest-wins guarantee is unmet on the primary macOS target. The failure is silent (no error, wrong timestamp), so it must be proven by round-trip probe, not assumed. The mechanism must also be feature-probed by `preflight-dest` (FR-I7), which records "achievable granularity and capability" — Q-21 supplies what that probe actually calls.

**Background / prior art.** Per DD-11 the adapter owns "timestamp setting including birthtime where the OS allows"; FR-P7 mandates a catalog + `_meta/` manifest fallback where it cannot; DD-9(d) reiterates metadata is authoritative in the catalog, never dependent on FS fidelity. Concrete APIs to confirm:
- **macOS (primary, v1-complete):** `setattrlist(2)` with `ATTR_CMN_CRTIME` (a `struct timespec`, nanosecond field but APFS resolution is ~1 ns, HFS+ 1 s) is the programmatic path; the `SetFile -d` CLI (Xcode tools) and `/usr/bin/mdls`-adjacent tooling are legacy alternates. Python reaches `setattrlist` via `ctypes` against `libSystem`, or shells to `SetFile`. Note `os.utime` sets atime/mtime only — never birthtime.
- **Windows:** `SetFileTime` (kernel32) with the `ftCreationTime` `FILETIME` (100-ns ticks since 1601) via `pywin32` (`win32file.SetFileTime`) or `ctypes`; NTFS stores 100-ns resolution.
- **Linux:** no portable syscall sets `statx` `STATX_BTIME`; `utimensat` covers atime/mtime only. ext4/xfs record btime but expose no set path; btrfs likewise. Expected outcome: **documented "not supported → catalog fallback"** per FR-P7/G-5.

**Sub-questions.**
- macOS: does `ctypes`+`setattrlist` reliably set crtime on APFS and on exFAT/FAT destinations, and what granularity round-trips (ns vs 1 s vs 2 s on FAT, G-5)?
- Does setting birthtime *later than* current mtime, or to a very old date (1984 HFS epoch, pre-1980 FAT floor), get clamped or rejected?
- Windows: does `SetFileTime` round-trip on NTFS, exFAT, and ReFS destinations at 100-ns granularity?
- Linux: is there *any* filesystem/tool combination (e.g. `debugfs -w set_inode_field` on ext4) that is safe enough to offer, or is catalog-only fallback the sole answer?
- How does each map onto the FR-I7 preflight's "birthtime set-and-read-back where the platform offers it (record achievable granularity and capability)"?

**Method.** Implement a probe harness that writes a temp file to the *actual runtime destination* mount, sets birthtime to a known sentinel (e.g. 2001-02-03T04:05:06.123456789Z), reads it back via the OS read path already used by FR-S1, and diffs value + inferred granularity. Run per OS × per destination FS type reachable in the test matrix: macOS 14/15 on APFS + exFAT; Windows 10/11 on NTFS + exFAT; Linux (current LTS) on ext4 + xfs + exFAT (to confirm the negative). This is exactly the FR-I7 round-trip probe, run per FR-I7's stated procedure. Test both the `ctypes`/native-API path and any CLI fallback and prefer the in-process API.

**Deliverable.** The adapter method contract `set_birthtime(path, ts) -> SetResult{applied: bool, granularity_ns: int|None, mechanism: str}` with the confirmed mechanism per OS (macOS: `setattrlist ATTR_CMN_CRTIME`; Windows: `SetFileTime ftCreationTime`; Linux: documented **not supported → catalog/`_meta/` fallback** per FR-P7), plus the granularity values FR-I7 must record for each destination FS.

**Decision rule / acceptance.** Answered when: (a) macOS and Windows set-then-read-back matches the sentinel within the FS's documented granularity on every FS in the matrix; (b) the Linux negative is confirmed and the catalog fallback path is exercised end-to-end (birthtime absent on disk, present and authoritative in catalog + `_meta/`, `verify-archive` unaffected); (c) FR-I7 preflight reports the correct capability/granularity for each probed destination.

**Effort & risk.** M · Med (macOS `ctypes`/`setattrlist` marshalling and FAT/exFAT clamping edge cases; Linux outcome is low-risk since fallback is the spec's expectation).

**Research findings (2026-07-05).**

- **macOS is confirmed settable via `setattrlist(2)` + `ATTR_CMN_CRTIME`.** This is a documented, supported syscall since OS X 10.5; the crtime is a `struct timespec` and APFS stores it at nanosecond resolution ([setattrlist(2) man page](https://developer.apple.com/library/archive/documentation/System/Conceptual/ManPages_iPhoneOS/man2/setattrlist.2.html); [golang/go#22528 confirms setattrlist gives ns crtime on APFS](https://github.com/golang/go/issues/22528)). Python reaches it via `ctypes` against `libSystem` — the `mactime` project (Bobronium/mactime) is a working reference implementation of exactly these getattrlist/setattrlist ctypes bindings ([GitHub](https://github.com/Bobronium/mactime), [PyPI](https://libraries.io/pypi/mactime)). Reported floor for birthtime is ~1901-12-13 20:45:52 UTC (negative `timespec`); values below are rejected. `os.utime` sets atime/mtime **only**, never birthtime — confirmed.
- **`SetFile -d` (Xcode CLI) is a legacy fallback only.** Carbon tools including `/usr/bin/SetFile` were deprecated with Xcode 6 and were designed for HFS+, which is seconds-only, so timestamps are truncated to 1 s ([SetFile(1) man page](https://keith.github.io/xcode-man-pages/SetFile.1.html); [ss64 SetFile](https://ss64.com/mac/setfile.html)). Prefer the in-process `setattrlist` path; keep `SetFile` only where the CLI is present and ctypes is unavailable.
- **Windows is confirmed settable via `SetFileTime` (`ftCreationTime`).** `FILETIME` = 100-ns intervals since 1601-01-01 UTC; NTFS stores full 100-ns resolution ([SetFileTime](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-setfiletime); [FILETIME](https://learn.microsoft.com/en-us/windows/win32/api/minwinbase/ns-minwinbase-filetime); [File Times](https://learn.microsoft.com/en-us/windows/win32/sysinfo/file-times)). Reachable from Python via `win32file.SetFileTime` (pywin32) or the `win32-setfiletime` PyPI helper ([PyPI](https://pypi.org/project/win32-setfiletime/), [source](https://github.com/lahma0/win32-setfiletime)). **Caveat to design around:** `win32file.SetFileTime` applies a local-timezone transform to naive datetimes — pass UTC `FILETIME` values or account for the offset, or the round-trip is silently wrong ([pywin32 bug #584](https://sourceforge.net/p/pywin32/bugs/584/)).
- **FAT/exFAT granularity (both OSes):** Microsoft documents FAT create-time resolution at **10 ms**, write-time at **2 s**, access at 1 day, and a pre-1980 date floor ([File Times](https://learn.microsoft.com/en-us/windows/win32/sysinfo/file-times)). Expect birthtime to quantise to 10 ms and old sentinels to clamp on FAT; exFAT behaves similarly. This is the round-trip granularity FR-I7 must record per destination FS.
- **Linux — confirmed effectively NOT settable via public API.** `statx`/`STATX_BTIME` and `utimensat` can *read* btime but expose no *set* path; ext4/xfs/btrfs record btime with no supported setter. The only known write path is `debugfs -w`'s `set_inode_field`/`sif crtime` on ext4, which writes the raw inode field directly ([Righteous IT: "More on EXT4 Timestamps and Timestomping"](https://righteousit.com/2024/09/04/more-on-ext4-timestamps-and-timestomping/), via search snippet — DNS-blocked at fetch time). This is a forensic/timestomping technique: it requires root, writes the block device beneath a live filesystem (cache-coherency hazard — the inode changes but the page cache lags, so it should be done unmounted), and has no xfs equivalent. It is **not safe to offer on a destination in use** → the spec's expected catalog/`_meta/` fallback (FR-P7, G-5) is the sole answer for Linux.

_Per-OS mechanism:_ macOS → `setattrlist(2)` with `ATTR_CMN_CRTIME` via `ctypes`/`libSystem` (ns on APFS, 1 s HFS+); `SetFile -d` legacy CLI fallback. Windows → `SetFileTime` with `ftCreationTime` via `win32file`/`ctypes` (100-ns NTFS/ReFS, ~10-ms FAT/exFAT). Linux → **no supported setter**; read-only via `statx STATX_BTIME`; `debugfs sif crtime` exists but is unsafe/forensic → catalog + `_meta/` manifest fallback.

_Answerable now:_ The set-mechanism, the library binding, the resolution ceiling per FS, and the Linux negative are all settled from primary docs. macOS and Windows both have documented in-process APIs; `os.utime` is confirmed inadequate for birthtime.

_Still gated on real data:_ The actual round-trip values FR-I7 must record — ns fidelity on the real APFS destination, the 10-ms/2-s quantisation and pre-1980 clamp on the specific exFAT/FAT test media, and confirming setting crtime later than mtime or to a very old sentinel is accepted (not clamped/rejected) on each real destination FS. The pywin32 timezone transform must be verified with a UTC-sentinel round-trip on real NTFS/exFAT.

---

### Q-22 — Windows read-only / write-protect enforcement
**Type:** R/D · **Gates:** NFR-12 (M6) · **Depends on:** none

**Question.** On Windows, what is the adapter's best-available per-volume write-protect mechanism for source drives, and is NFR-1's in-code "no write syscalls" guarantee the *sole* enforcement there — i.e. is there any reliable OS-level read-only mount to layer on top, or does Windows rely entirely on the code-audit guarantee?

**Why it matters.** G-2 says "Windows: per-volume write-protect is inconsistent," and DD-5 lists "Windows: volume write-protect where available." NFR-1 is a **[M]** guarantee ("No code path writes to source drives") verified by code audit + mount-flag check in scan preflight, and M4 counts zero drive-modification incidents. If Windows offers no dependable read-only mount, the design must explicitly declare the code-level guarantee as primary and record that decision, rather than leave preflight asserting a protection that isn't there — a false sense of safety is the risk.

**Background / prior art.** DD-5/G-2 establish the layered stance: "the platform adapter applies the best available mechanism, preflight warns otherwise, and NFR-1's guarantee is enforced in code (no write syscalls) rather than trusted to the mount." Windows mechanisms to evaluate:
- **`diskpart` `attributes disk set readonly`** — disk-scoped, persists on the device object, requires admin, affects the whole physical disk not a single volume.
- **Registry `StorageDevicePolicies\WriteProtect`** — global to all removable media, not per-volume; blunt.
- **Mounting read-only via `mountvol` / `DefineDosDevice`** — no reliable per-volume RO flag for arbitrary FS the way Linux `mount -o ro` gives.
- **Filter-driver / VSS snapshot** approaches — out of scope (no drivers, NG7/G-10).
Contrast with the working paths on the other OSes the adapter already implements: macOS `diskutil mount readOnly` (DD-5), Linux `mount -o ro` (reliable per G-2). Windows is the weak link the brief must characterize.

**Sub-questions.**
- Does `diskpart ... readonly` reliably block writes on USB-attached source disks across Windows 10/11, and does it survive replug within a session? Does it need admin (acceptable for this technical single-user, A1)?
- Is there any *volume*-scoped (not disk-scoped, not machine-global) RO mechanism?
- What does the FR-D5/scan preflight "mount-flag check" actually query on Windows, and what should it report when no RO flag exists?
- Should the adapter attempt `diskpart` RO and fall back to code-guarantee-only with a prominent preflight warning (per G-2's "preflight warns otherwise")?

**Method.** On Windows 10 and 11, attach a USB source volume and test each mechanism: attempt a write via normal FS API after applying it (expect failure if RO holds); measure whether it is disk- vs volume-scoped; confirm admin requirement; confirm it does not persist destructively after detach. Audit the core codebase to confirm zero write syscalls target source mount points (this is NFR-1's stated verification). Verify the scan preflight's mount-flag check reports the true protection state.

**Deliverable.** Adapter contract `mount_source_readonly(volume) -> ReadOnlyResult{mechanism: str, scope: 'disk'|'volume'|'none', enforced_by: 'os'|'code-only'}` with the confirmed Windows mechanism (or documented "no reliable per-volume RO → code-guarantee is sole enforcement, preflight warns"), plus a decision record stating whether NFR-1's no-write-syscall audit is primary on Windows.

**Decision rule / acceptance.** Answered when: (a) the best-available Windows mechanism is confirmed by write-attempt test and its scope documented; (b) a decision is recorded on whether code-only enforcement is the sole guarantee on Windows; (c) scan preflight's mount-flag check correctly reflects the achieved protection and warns per G-2 when none exists; (d) the NFR-1 code audit confirms no source-write path exists.

**Effort & risk.** S–M · Med (mechanism testing is quick; the design call — accepting code-only enforcement on Windows — carries the M4 data-safety stakes and must be explicit).

**Research findings (2026-07-05).**

- **`diskpart` offers both disk- and volume-scoped read-only attributes.** `attributes disk set readonly` marks the whole physical disk read-only; a distinct `attributes volume set readonly` marks just the selected volume/partition — so a *volume*-scoped RO mechanism does exist, contrary to the brief's tentative "no volume-scoped" framing ([ComputerHope: USB write-protect via diskpart](https://www.computerhope.com/issues/ch001617.htm); [TenForums: enable/disable disk write protection](https://www.tenforums.com/tutorials/3548-enable-disable-disk-write-protection-windows.html)). Both require an elevated (admin) `diskpart` session — acceptable for the single technical user (A1). Note these are advisory OS attribute flags, not a kernel mount-mode like Linux `mount -o ro`; multiple independent write-block layers exist (group policy, disk attribute, volume attribute, filesystem state, and the USB controller itself), and clearing one does not clear the others ([Microsoft Q&A: BitLocker USB read-only](https://learn.microsoft.com/en-us/answers/questions/1467968/bitlocker-protected-usb-drive-becomes-read-only)).
- **`StorageDevicePolicies\WriteProtect` is machine-global for all removable media** — blunt, not per-volume, and affects the whole host; unsuitable as the per-source mechanism ([ComputerHope](https://www.computerhope.com/issues/ch001617.htm)).
- **BitLocker read-only is not a usable general mechanism** — its read-only state is a side effect of encryption/policy (e.g. "deny write unless BitLocker-encrypted"), tied to unlock/decryption, and orthogonal to archiving arbitrary source drives ([Microsoft Q&A](https://learn.microsoft.com/en-us/answers/questions/1467968/bitlocker-protected-usb-drive-becomes-read-only); [ittrip](https://en.ittrip.xyz/windows11/bitlocker-usb-readonly)).
- **There is no arbitrary-FS per-volume RO *mount mode* equivalent to Linux `mount -o ro`.** `mountvol`/`DefineDosDevice` manage mount points, not a read-only flag. The diskpart volume/disk attribute is the best-available OS layer; it is an attribute on the device/volume, not a mount option — and its persistence across replug within a session is exactly the point that must be re-tested on real hardware.
- **Design conclusion (matches G-2/DD-5/NFR-1):** Windows should apply `attributes volume set readonly` (falling back to `attributes disk set readonly`) as a best-available advisory layer, and **NFR-1's in-code no-write-syscall guarantee should be recorded as the *primary* enforcement on Windows**, with preflight warning when only the code guarantee is in force. This mirrors the spec's layered stance and avoids the "false sense of safety" failure the brief warns about.

_Per-OS mechanism:_ macOS → `diskutil mount readOnly` (working, DD-5). Linux → `mount -o ro` (reliable kernel mount mode, G-2). Windows → `diskpart attributes volume set readonly` (volume-scoped) or `attributes disk set readonly` (disk-scoped), both admin-only advisory attribute flags; no kernel RO mount mode → **code-level NFR-1 guarantee is primary**, OS attribute is defence-in-depth, preflight warns.

_Answerable now:_ Windows *does* have a volume-scoped RO attribute (`attributes volume set readonly`), resolving the brief's open "is there any volume-scoped mechanism" sub-question in the affirmative. The design call — code-only guarantee as primary on Windows, OS attribute as advisory layer — is well-supported by the literature and should be recorded as a decision.

_Still gated on real data:_ Whether the diskpart RO attribute actually blocks a write via the normal FS API on a USB-attached source across Win 10/11; whether it survives replug within a session; that it leaves no destructive persistent state after detach; and what the scan-preflight mount-flag check can actually query on Windows (it must report "no kernel RO flag; code-guarantee active" rather than asserting protection that isn't a mount mode).

---

### Q-23 — SMART over USB bridges
**Type:** R · **Gates:** M0 · **Depends on:** none

**Question.** Which `smartctl -d <type>` device-type autodetection strategy maximizes SMART availability across the common USB-SATA/USB-NVMe bridges in the drive carousel, and how is the "absence of SMART data is recorded, never treated as healthy" rule codified in the adapter and catalog?

**Why it matters.** FR-D5 **[M]** queries SMART at every attach as one input to warn-and-stop; §7.2 fixes the stack on `smartctl --json` with `-d sat` for USB bridges. G-13 is explicit: "Many USB bridges block SMART passthrough (`smartctl -d sat` helps but not always) ... Absence of SMART data is recorded, never treated as 'healthy'." Getting the device-type probe order right materially increases how often real health data is available; getting the absence-handling wrong would let a failing drive read as fine, defeating FR-D5 and risking M4. This gates M0 (safe attach/scan).

**Background / prior art.** FR-D5/G-13 make the read-error/latency monitor (Q-1) the always-available primary signal and SMART the corroboration-when-available layer. `smartctl` device types to sweep: `-d auto` (default), `-d sat` (SAT passthrough, most common USB-SATA), `-d sat,12`/`sat,16` (ATA passthrough command length variants), `-d usbjmicron`, `-d usbsunplus`, `-d usbcypress`, `-d usbprolific`, `-d nvme` and `-d sntasmedia`/`sntjmicron` (USB-NVMe bridges). smartmontools ships a USB-ID → device-type map (`drivedb`); the adapter must decide whether to trust auto-detection, consult USB VID:PID, or brute-force a probe sequence. Optical drives and flash sticks expose no meaningful health data (G-13, §7.2) — expected absence, not failure.

**Sub-questions.**
- Does `-d sat` alone cover most modern bridges, or is an ordered probe (`auto → sat → sat,12 → usbjmicron → usbprolific → nvme`) needed to maximize hits?
- Should the adapter read the USB VID:PID and map to a known `-d` type (mirroring smartmontools drivedb) before probing, to avoid slow/risky brute-force?
- How is "SMART unavailable" distinguished in the catalog from "SMART queried, drive healthy" and from "SMART reports pre-fail" — three distinct states FR-D5 must not conflate?
- Does an unsupported `-d` probe ever *hang* or reset the bridge (interacting with G-24 optical retry storms / FR-D5 timeouts)? Bound the probe with a timeout.
- Optical/flash: confirm absence is recorded as `smart=unavailable`, media health falls to the read-error monitor.

**Method.** On the primary macOS workstation (A1) plus a Linux host, attach a representative set of USB enclosures/bridges (USB-SATA 2.5"/3.5", a USB-NVMe enclosure, a bare flash stick, a USB DVD reader) and run `smartctl --json --scan` and per-type `smartctl --json -x -d <type>` across the probe sequence, timing each and recording which type yields valid data per bridge. Record the JSON `smart_status.passed` / attribute presence. Verify the timeout bound prevents hangs. Codify the resulting probe order and the tri-state recording.

**Deliverable.** Adapter contract `query_smart(device) -> SmartResult{status: 'passed'|'prefail'|'unavailable', device_type: str|None, attributes: {...}}` with the confirmed autodetection strategy (VID:PID map first, then ordered `-d` probe with per-attempt timeout), and the codified rule that `unavailable` is a distinct catalog state never mapped to healthy (G-13), corroborating the FR-D5 read-error monitor which remains primary.

**Decision rule / acceptance.** Answered when: (a) a probe order is chosen that yields valid SMART on the majority of tested USB-SATA bridges and correctly returns `unavailable` (not error, not healthy) on optical/flash and SMART-blocking bridges; (b) no probe hangs beyond the timeout; (c) the catalog tri-state is implemented and FR-D5's decision logic treats `unavailable` as "no positive health signal → rely on read-error monitor."

**Effort & risk.** M · Med (outcome depends on the specific enclosure population; hardware availability for the bridge matrix is the main constraint, and `-d` mis-probes can disturb flaky bridges).

**Research findings (2026-07-05).**

- **SMART over USB requires the bridge to pass SAT (SCSI-ATA Translation) / ATA pass-through.** `-d sat` is the common case for USB-SATA; `-d sat,12` and `-d sat,16` select the ATA-pass-through command length (12- vs 16-byte CDB) for bridges that only accept one form ([smartmontools USB support discussion; Arch/OMV/Proxmox threads](https://forum.openmediavault.org/index.php?thread%2F57878-how-to-enable-smart-for-usb-nvme-enclosures-omv-8%2F=)).
- **Vendor-specific USB-SATA device types that are supported:** `-d usbjmicron` (JMicron) and `-d usbsunplus` (Sunplus) — both vendors supplied ATA-pass-through specs — plus `-d usbcypress`. **Prolific is the notable gap: there is no `-d usbprolific` because Prolific never provided specifications** ([smartmontools-support: Prolific PL2773 request](https://smartmontools-support.narkive.com/IhmudjXH/prolific-pl2773-usb-bridge-support)). So Prolific-based enclosures frequently yield no SMART at all → must record `unavailable`.
- **USB-NVMe enclosures use separate `snt*` types:** `-d sntjmicron` (JMicron JMS583), `-d sntrealtek` (Realtek RTL9210 — though on recent kernels/macOS the RTL9210 at USB ID `0bda:9210` is often accessible with no special flag), and `-d sntasmedia` (ASMedia) ([smartmontools #1315 RTL9210](https://www.smartmontools.org/ticket/1315)). NVMe bridges need a bridge-specific NVMe-pass-through, so the probe set differs from SATA.
- **UAS vs BOT matters.** Some bridges implement SAT correctly under BOT but break it in UAS mode; Linux then sets the `NO_ATA_1X` quirk which *disables* pass-through. Known problem chipsets include several Seagate enclosures, Initio INIC-3069, and VIA VL711 ([openmediavault how-to thread](https://forum.openmediavault.org/index.php?thread%2F57878-how-to-enable-smart-for-usb-nvme-enclosures-omv-8%2F=); [Arch forums](https://bbs.archlinux.org/viewtopic.php?id=245295)).
- **smartmontools ships a USB VID:PID → device-type map (drivedb),** consulted by `-d auto`; `smartctl --scan` reports what it detects. Recommended strategy: try `-d auto` (uses drivedb) first, then an ordered fallback probe (`sat → sat,12 → sat,16 → usbjmicron → usbsunplus → usbcypress`, and `sntjmicron/sntrealtek/sntasmedia` for NVMe enclosures), each bounded by a timeout. Reading VID:PID and mapping before brute-forcing avoids disturbing flaky bridges.
- **Tri-state recording (G-13):** `passed` (SMART queried, no pre-fail), `prefail` (SMART reports impending failure), `unavailable` (no pass-through / optical / flash). `unavailable` must never map to healthy — it means "no positive health signal, fall to the read-error/latency monitor." Optical and flash inherently expose no meaningful SMART → expected `unavailable`, not error.

_Per-OS mechanism:_ All OSes use the same `smartctl --json` tool via the adapter. macOS/Linux/Windows share the `-d` type namespace; the difference is enclosure population, not OS. Auto-detection order: drivedb (`-d auto`) → VID:PID map → ordered `-d` probe with per-attempt timeout. NVMe enclosures branch to `snt*` types.

_Answerable now:_ The device-type namespace, which vendors are supported vs unsupported (Prolific unsupported), the UAS/`NO_ATA_1X` failure mode, the drivedb auto-detect mechanism, and the correct tri-state semantics are all settled. The probe-order and timeout-bounding design is derivable now.

_Still gated on real data:_ Which specific enclosures in the actual carousel pass SMART and under which `-d` type; whether any unsupported `-d` probe hangs or resets a specific flaky bridge (bounding-timeout must be validated per enclosure); and confirming optical/flash return `unavailable` cleanly rather than an error that the code might misclassify.

---

### Q-24 — Non-macOS volume identity
**Type:** R · **Gates:** NFR-12 · **Depends on:** none

**Question.** What are the Linux (`lsblk`+udev) and Windows (WMI) equivalents of the macOS `diskutil info` volume UUID that the adapter already uses (FR-D1), and how stable are those identifiers across replug and across reformat — mirroring the macOS identity path so FR-D3's auto-suggest works cross-OS?

**Why it matters.** FR-D1 **[M]** captures "volume UUID (platform adapter; e.g. `diskutil info` on macOS)" as the primary identity signal; FR-D3 uses it to *propose* the best catalog match on every attach (auto-detection only suggests; the human confirms). FR-D3a blocks scan/ingest when recorded UUID/capacity/fs-type contradict the user's confirmation. If the Linux/Windows identity signal is missing or unstable, the auto-suggest degrades to the fs-signature heuristic and the FR-D3a contradiction check misfires — degrading cross-OS usability though never safety (the human decision is authoritative, FR-D3). This is a core NFR-12 portability parity item.

**Background / prior art.** DD-11 assigns "volume enumeration & identity (diskutil / lsblk+udev / WMI)" to the adapter. RESEARCH.md flags the failure mode directly: fclones' cache keyed on `dev_t`+inode is "unstable across USB replugs on macOS" (§Duplicate finders) — a warning that runtime device paths are *not* stable identity. G-1 notes FAT32 media and optical discs often have *no* UUID, so the mandatory physical-description sticker (FR-D1) is the durable fallback there. Concrete signals:
- **Linux:** `lsblk -o NAME,UUID,PARTUUID,FSTYPE,SERIAL,SIZE --json`; udev `ID_FS_UUID`, `ID_PART_TABLE_UUID`, `ID_SERIAL_SHORT` (`udevadm info`); `/dev/disk/by-uuid`, `/dev/disk/by-id`. Filesystem UUID (set at mkfs) vs partition PARTUUID vs hardware serial — different stability profiles.
- **Windows:** WMI `Win32_Volume.SerialNumber` (FS volume serial, changes on reformat), `Win32_DiskDrive.SerialNumber` (hardware), `MSFT_Volume.UniqueId` / Volume GUID path (`\\?\Volume{GUID}\`), `Win32_LogicalDisk.VolumeSerialNumber`. Modern access is via the `Storage` CIM classes / PowerShell `Get-Volume`, not just legacy WMI.
- **macOS baseline (confirmed):** `diskutil info -plist` → `VolumeUUID` (FS-level, stable until reformat) + `DiskUUID` + hardware `IORegistry` serial.

**Sub-questions.**
- Which Linux signal best matches macOS `VolumeUUID` semantics (FS UUID stable across replug, changes on reformat): `ID_FS_UUID`? And which is the hardware-serial analog for the FR-D1 "hardware serial where available" field?
- Which Windows identifier is the true FS-UUID analog vs a per-mount volume-serial that changes on reformat? Confirm behavior of `Win32_Volume.SerialNumber` vs Volume GUID.
- Stability tests: does each identifier survive unplug/replug unchanged (must)? Does each change on reformat (must, so FR-D3a detects "drive was reformatted")?
- For FAT/exFAT and optical with no/weak UUID, does the adapter fall back to the fs-signature heuristic + physical description (FR-D1/D3) consistently across OSes?

**Method.** On Linux (current LTS) and Windows 10/11, enumerate a set of USB source volumes (ext4, NTFS, exFAT, FAT32, plus a DVD) via the candidate APIs, capturing every identity field. For each: unplug/replug 3× and confirm the chosen identifier is byte-identical (round-trip stability probe, FR-I7 spirit); then reformat and confirm the FS-UUID analog changes while any hardware serial persists. Compare the resulting semantics table against the macOS `diskutil` baseline to confirm the adapter returns a consistent `VolumeIdentity` shape.

**Deliverable.** Adapter contract `volume_identity(mount) -> VolumeIdentity{volume_uuid: str|None, hardware_serial: str|None, fs_type: str, capacity: int, label: str|None}` with the confirmed source field per OS (Linux `ID_FS_UUID` + `ID_SERIAL_SHORT` via udev/lsblk; Windows FS-UUID analog + `Win32_DiskDrive.SerialNumber` via CIM/WMI), plus the documented no-UUID fallback (fs-signature + FR-D1 physical description) for FAT/optical, all mirroring the macOS `diskutil` path.

**Decision rule / acceptance.** Answered when: (a) each OS returns a volume_uuid analog that is replug-stable and reformat-sensitive on FS types that carry one; (b) the no-UUID media path (FAT/optical) degrades gracefully to fs-signature + sticker per FR-D1/G-1 on all OSes; (c) FR-D3a's contradiction check (UUID/capacity/fs mismatch) is demonstrated firing correctly on a reformatted drive on Linux and Windows.

**Effort & risk.** M · Low–Med (APIs are well-documented; the real work is the replug/reformat stability matrix, and Windows' several overlapping serial concepts need disambiguation).

**Research findings (2026-07-05).**

- **Linux — `ID_FS_UUID` is the direct `VolumeUUID` analog.** A filesystem UUID is a 128-bit ID assigned at mkfs; it is stable across replug and changes only on reformat (or deliberate tune2fs/xfs_admin change) — exactly the macOS `VolumeUUID` semantics ([blkid(8)](https://man7.org/linux/man-pages/man8/blkid.8.html); [linuxconfig: retrieve/change UUID](https://linuxconfig.org/how-to-retrieve-and-change-partitions-universally-unique-identifier-uuid-on-linux)). Exposed via `blkid`, `udevadm info` (`ID_FS_UUID`), `/dev/disk/by-uuid`, and `lsblk -o NAME,UUID,PARTUUID,FSTYPE,SERIAL,SIZE --json`. The **hardware-serial analog** for the FR-D1 "hardware serial where available" field is `ID_SERIAL_SHORT` (`/dev/disk/by-id`), which persists across both replug and reformat. `PARTUUID` (`ID_PART_ENTRY_UUID`) is partition-table-tied: it survives a filesystem reformat but changes if the partition table is rewritten — so it is *not* the reformat-sensitive signal FR-D3a wants; use `ID_FS_UUID` for reformat detection.
- **Windows has three distinct concepts that must not be conflated:**
  - **Volume Serial Number (VSN)** — 32-bit, OS-assigned at format, from `Win32_LogicalDisk.VolumeSerialNumber` / `GetVolumeInformation`. **This is the closest `VolumeUUID` analog: replug-stable, changes on reformat** — but only 32-bit, so collision-prone across a 50-drive corpus ([Win32_LogicalDisk](https://learn.microsoft.com/en-us/windows/win32/cimwin32prov/win32-logicaldisk); [GetVolumeInformation](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-getvolumeinformationa)).
  - **Volume GUID path `\\?\Volume{GUID}\`** (`Get-Volume … UniqueId`) — assigned by the Mount Manager on first attach and stored under `HKLM\SYSTEM\MountedDevices`, keyed to the disk signature + partition offset. It is replug-stable but **survives a quick reformat** (it is a *mount* identity, not a filesystem identity), so it is the wrong signal for FR-D3a reformat detection though excellent for stable unique identity ([Morgan Simonsen: Volume GUID](https://morgansimonsen.com/2009/01/26/displaying-the-volume-guid-of-a-volume-2/); [WinTips](https://www.wintips.org/how-to-find-volume-guid-list-volume-guids-per-disk/)).
  - **Hardware serial** — `Win32_DiskDrive.SerialNumber` / `Win32_PhysicalMedia.SerialNumber` — the manufacturer serial, distinct from VSN, persists across reformat; the FR-D1 hardware-serial analog ([SevenForums discussion](https://www.sevenforums.com/hardware-devices/178466-two-drives-same-volume-serial-number.html)). The **disk signature** (MBR) / GPT disk GUID (`diskpart detail`) is the disk-level identity.
  - Practical recommendation: use **VSN for reformat-sensitivity (FR-D3a)** and pair it with the **Volume GUID and/or hardware serial for replug-stable uniqueness** to overcome VSN's 32-bit collision risk. Access via CIM/`Storage` classes (`Get-Volume`, `Get-Disk`) rather than only legacy WMI.
- **macOS baseline (confirmed):** `diskutil info -plist` → `VolumeUUID` (FS-level, stable-until-reformat) + `DiskUUID` + IORegistry hardware serial — the reference the other two OSes are mapped against.
- **No/weak-UUID media (FAT/exFAT, optical):** FAT/exFAT carry only a short 32-bit volume ID (blkid shows it as e.g. `1234-ABCD`), and optical often has none (G-1). Across all OSes the adapter falls back to the fs-signature heuristic + the mandatory FR-D1 physical-description sticker — consistent with the macOS path.

_Per-OS mechanism:_ macOS → `diskutil info -plist VolumeUUID` (+ IORegistry serial). Linux → `ID_FS_UUID` via `blkid`/`udevadm`/`lsblk --json` (reformat-sensitive) + `ID_SERIAL_SHORT` (hardware). Windows → `Win32_LogicalDisk.VolumeSerialNumber`/`GetVolumeInformation` VSN (reformat-sensitive) + `\\?\Volume{GUID}` / `Get-Volume UniqueId` (replug-stable) + `Win32_DiskDrive.SerialNumber` (hardware). Fallback everywhere → fs-signature + physical sticker.

_Answerable now:_ The field-by-field semantic mapping to the macOS `VolumeUUID` baseline is settled from primary docs, including the key Windows disambiguation (VSN is reformat-sensitive; Volume GUID is not; the two serve different roles). The `VolumeIdentity` contract can be specified now.

_Still gated on real data:_ The replug (×3, byte-identical) and reformat stability matrix must be run on the actual USB media set to confirm each chosen identifier behaves as documented — especially that the Windows VSN reliably changes on reformat while Volume GUID/hardware serial persist, and that FR-D3a's contradiction check fires correctly on a reformatted drive on both Linux and Windows.

---

### Q-25 — watchdog on network-mounted destinations
**Type:** R · **Gates:** M6 · **Depends on:** Q-5 (supplies its polling-interval default)

**Question.** On the user's actual runtime destination mount, do native filesystem events (FSEvents / inotify / ReadDirectoryChangesW via `watchdog`) actually fire for files dropped into `INGEST/`, or — for network-backed mounts (SMB/NFS) — is `watchdog`'s `PollingObserver` mandatory? The answer sets whether polling is the default and thereby fixes Q-5's polling-interval choice.

**Why it matters.** FR-W1 **[M]** requires `watch` to monitor `INGEST/` via the platform event API "with polling fallback for event-less mounts," and M6 requires every dropped file archived-or-queued within 24 h with "zero files silently lost or stalled." §7.2 already anticipates "polling observer as universal fallback for network mounts." Since the destination is deliberately destination-agnostic and often a network share (NFR-10, DD-9 — "network share" is an explicitly named topology in A2), native events frequently *don't* fire over SMB/NFS. If the adapter defaults to native events on such a mount, drops are silently missed until the slow rescan (FR-W1) catches them — a direct M6 violation. The startup + slow-timer rescan (FR-W1) is the crash-safety net, but relying on it as the primary mechanism blows the 24 h latency target.

**Background / prior art.** DD-11 assigns "filesystem-event monitoring (FSEvents / inotify / ReadDirectoryChangesW via `watchdog`)" to the adapter; §7.2 pins `watchdog ≥4.0` precisely because it gives "One API over FSEvents / inotify / ReadDirectoryChangesW ... polling observer as universal fallback for network mounts." Known behavior to confirm empirically:
- **macOS FSEvents / SMB:** FSEvents is a local-volume facility; events for changes made *by other hosts* to an SMB/AFP mount are unreliable — `watchdog`'s `FSEventsObserver` may see local writes but miss remote ones.
- **Linux inotify / NFS/SMB (cifs):** inotify famously does *not* deliver events for changes originating on another NFS client/server; cifs is similarly unreliable.
- **Windows ReadDirectoryChangesW / SMB:** works for many SMB shares but not guaranteed for all backends.
- **`watchdog.observers.polling.PollingObserver`:** the universal fallback, cost = a full `stat` walk per interval — directly interacts with Q-5's slow-timer/polling cadence and Q-4's quiescence window.
This connects to G-23 (files still being written) since FR-W2.1 quiescence must hold regardless of how the file was discovered.

**Sub-questions.**
- Per OS, for a *local* destination (APFS/ext4/NTFS): do native `watchdog` events fire reliably and promptly for INGEST drops? (Expected yes — confirms native is the local default.)
- For SMB and NFS destinations, do native events fire (a) for local-host writes and (b) for remote-host writes into the share? (Expected: unreliable, especially remote-origin.)
- Can the adapter *auto-detect* a network mount (mount type from the OS mount table) and auto-select `PollingObserver`, rather than requiring manual config?
- What polling interval balances M6's 24 h latency against the `stat`-walk cost on a large `INGEST/` — i.e. what default does this hand to Q-5?
- Does the FR-W1 startup + slow-timer rescan adequately backstop any missed events on all mount types (crash-safety, NFR-2, FR-W4)?

**Method.** Stand up each destination type reachable in the matrix: local (APFS/ext4/NTFS), an SMB share, and an NFS export. For each, run a minimal `watchdog` observer (native, then `PollingObserver`) and drop files into `INGEST/` both from the watching host and from a *second* host writing to the share; record whether/when an event arrives, and latency. Detect the mount's FS/protocol via the OS mount table (macOS `mount`/`statfs f_fstypename`; Linux `/proc/mounts`; Windows `WNetGetConnection`/drive type) to prove auto-selection is feasible. Cross-check that the FR-W1 slow rescan discovers anything the observer missed.

**Deliverable.** Adapter contract `make_ingest_observer(dest) -> Observer` that auto-selects native vs `PollingObserver` from the detected mount type, plus a confirmed matrix of "native events reliable? Y/N" per (OS × local/SMB/NFS), the recommended polling interval default fed to Q-5, and the documented rule that network mounts default to polling with the rescan as backstop (or, if native proves reliable somewhere unexpected, that documented exception).

**Decision rule / acceptance.** Answered when: (a) native-event reliability is empirically confirmed per OS × mount-type, including the remote-write case; (b) the adapter auto-detects network mounts and selects the polling observer without manual config; (c) a polling interval is recommended that meets M6's 24 h bound at acceptable `stat`-walk cost, handed to Q-5; (d) a missed-event drop is shown to be caught by the FR-W1 rescan (no silent loss, FR-W4).

**Effort & risk.** M · Med (requires multi-host SMB/NFS test rigs; native-event behavior over network FS is notoriously version- and backend-dependent, so the safe conclusion — default to polling on network mounts — is likely and low-risk to adopt).

**Research findings (2026-07-05).**

- **Native FS-event APIs are designed for local filesystems and do NOT reliably fire for changes on network mounts** (SMB/CIFS, NFS). This is a fundamental constraint, not a `watchdog` bug: inotify (Linux), FSEvents/kqueue (macOS), and ReadDirectoryChangesW (Windows) target local volumes; on remote mounts they miss changes, especially those originating on another host ([watchdog PyPI](https://pypi.org/project/watchdog/); [watchdog #409 "Watching mounted drives"](https://github.com/gorakhargosh/watchdog/issues/409)).
- **`watchdog`'s `PollingObserver` is the documented universal fallback,** and the maintainers' guidance is explicit: for CIFS you must *explicitly* select `PollingObserver` rather than letting `watchdog` auto-pick an observer ([watchdog #409](https://github.com/gorakhargosh/watchdog/issues/409); [watchdog docs](https://pythonhosted.org/watchdog/api.html)). Its cost is a full `stat` walk per interval — directly the trade-off Q-5's interval must tune and Q-4's quiescence window interacts with.
- **Per-OS remote behavior:** macOS FSEvents is a local-volume facility — remote-origin writes to an SMB/AFP mount are unreliable/missed; Linux inotify does not deliver events for changes made by another NFS client/server and cifs is likewise unreliable; Windows ReadDirectoryChangesW works for many SMB shares (server-side change-notify) but is not guaranteed for all backends and is unreliable over the NFS client. The safe, low-risk conclusion the brief anticipated holds: **default to polling on any network-backed mount.**
- **Auto-detection of a network mount from the OS mount table is feasible** — so the adapter can auto-select `PollingObserver` without manual config: macOS via `statfs` `f_fstypename` (`smbfs`/`nfs`/`afpfs`) or `mount`; Linux via `/proc/mounts` / `findmnt` fstype (`cifs`/`nfs`/`nfs4`); Windows via `GetDriveType() == DRIVE_REMOTE` or `WNetGetConnection`. Local (APFS/ext4/NTFS) → native observer; network → `PollingObserver`.
- **Backstop:** the FR-W1 startup + slow-timer rescan is the crash-safety net that catches anything the observer missed on any mount type (NFR-2, FR-W4) — but it must not be relied on as the *primary* mechanism on network mounts, or the M6 24 h latency target is at risk. Polling primary + rescan backstop is the correct layering. Quiescence (FR-W2.1) must hold regardless of discovery path (G-23).

_Per-OS mechanism:_ Local default → native `watchdog` observer (FSEventsObserver / InotifyObserver / ReadDirectoryChanges). Network default → `watchdog.observers.polling.PollingObserver`, auto-selected from mount-table protocol detection (macOS `statfs f_fstypename`; Linux `/proc/mounts`; Windows `GetDriveType`/`WNetGetConnection`). Rescan backstops all.

_Answerable now:_ The literature settles that native events are unreliable on SMB/NFS (especially remote-origin writes) and that `PollingObserver` is the mandated fallback; that network mounts should default to polling; and that mount-type auto-detection is feasible on all three OSes. The adapter's auto-select design and the "network → polling, rescan backstops" rule can be committed now.

_Still gated on real data:_ Empirical native-vs-polling reliability and latency on the *user's actual* destination mount (local, then a real SMB share and NFS export), including the two-host remote-write case; and the concrete polling-interval default that meets M6's 24 h bound at acceptable `stat`-walk cost on a large `INGEST/` — the value handed to Q-5. A deliberately-missed-event drop must be shown caught by the FR-W1 rescan (no silent loss).
