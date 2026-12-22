"""CLI `klipin`: start | api | worker | doctor | update-ytdlp | qa-sheet | eval."""

import argparse
import os
import socket
import subprocess
import sys
import time


def _prepare_db() -> None:
    from klipin.config import get_config
    from klipin.db.backup import prepare_database
    from klipin.db.session import get_engine

    prepare_database(get_engine(), get_config().klipin_home)


def bind_sockets(hosts: list[str], port: int) -> list[socket.socket]:
    """Buka socket untuk tiap alamat loopback (BR-012); minimal satu harus berhasil."""
    import structlog

    socks = []
    for host in hosts:
        family = socket.AF_INET6 if ":" in host else socket.AF_INET
        sock = socket.socket(family, socket.SOCK_STREAM)
        if family == socket.AF_INET6:
            sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        try:
            sock.bind((host, port))
        except OSError as exc:
            sock.close()
            structlog.get_logger(__name__).warning("gagal bind", host=host, port=port,
                                                   error=str(exc))
            continue
        socks.append(sock)
    if not socks:
        raise SystemExit(f"Port {port} tidak bisa dipakai. Klipin mungkin sudah berjalan.")
    return socks


def cmd_api(args: argparse.Namespace) -> int:
    import uvicorn

    from klipin.config import get_config
    from klipin.logging import setup_logging

    cfg = get_config()
    setup_logging(cfg, "api")
    _prepare_db()
    if args.reload:
        # shortcut: mode dev --reload hanya bind alamat pertama (uvicorn reload tidak
        # menerima banyak socket); jalankan tanpa --reload untuk bind 127.0.0.1 + ::1.
        uvicorn.run("klipin.api.app:app", host=cfg.klipin_host[0], port=cfg.klipin_port,
                    reload=True, log_config=None)
        return 0
    socks = bind_sockets(cfg.klipin_host, cfg.klipin_port)
    config = uvicorn.Config("klipin.api.app:app", log_config=None)  # logging Klipin
    uvicorn.Server(config).run(sockets=socks)
    return 0


def cmd_worker(args: argparse.Namespace) -> int:
    from klipin.config import get_config
    from klipin.logging import setup_logging
    from klipin.worker.loop import run

    setup_logging(get_config(), "worker")
    return run()


def cmd_start(args: argparse.Namespace) -> int:
    from klipin.config import get_config
    from klipin.logging import setup_logging

    setup_logging(get_config(), "start")
    _prepare_db()  # sekali sebelum API & Worker jalan, agar tidak berebut migrasi
    procs = [
        subprocess.Popen([sys.executable, "-m", "klipin", name]) for name in ("api", "worker")
    ]
    try:
        # Bila salah satu proses mati, yang lain ikut dimatikan.
        while all(p.poll() is None for p in procs):
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        for p in procs:
            if p.poll() is None:
                p.terminate()
        for p in procs:
            try:
                p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                p.kill()
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    from klipin.config import get_config
    from klipin.doctor import print_report, run_checks

    checks = run_checks(get_config())
    print_report(checks)
    return 0 if all(c.ok for c in checks) else 1


def cmd_update_ytdlp(args: argparse.Namespace) -> int:
    from klipin import system

    print("Memperbarui yt-dlp…", flush=True)
    try:
        result = system.update_ytdlp()
    except system.UpdateError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(result["message"])
    return 0


def cmd_qa_sheet(args: argparse.Namespace) -> int:
    from klipin.config import get_config
    from klipin.db.backup import prepare_database
    from klipin.db.session import make_engine
    from klipin.qa_sheet import QaSheetError, generate_qa_sheets

    cfg = get_config()
    eng = make_engine(cfg.klipin_home)
    try:
        prepare_database(eng, cfg.klipin_home)
        res = generate_qa_sheets(eng, cfg.klipin_home, args.clip_id)
    except QaSheetError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    finally:
        eng.dispose()
    print(f"Kontak sheet: {res.contact_sheet_path}")
    print(f"Pratinjau HP: {res.mobile_path}")
    return 0


def cmd_eval(args: argparse.Namespace) -> int:
    """T-061/T-062 (09-testing.md §4.2): potong & transkripsi A/B, acuan, skor, laporan."""
    import os

    from klipin import evaluation as ev
    from klipin import secrets
    from klipin.config import get_config
    from klipin.db.backup import prepare_database
    from klipin.db.session import make_engine
    from klipin.providers.transcriber import TranscriberError

    cfg = get_config()
    home = cfg.klipin_home
    eng = make_engine(home)
    try:
        prepare_database(eng, home)
        if args.eval_command == "transcribe":
            fake = cfg.klipin_providers == "fake"
            if not fake and not args.ya:
                print("Perintah ini memanggil API transkripsi berbayar (10 menit audio). "
                      "Ulangi dengan --ya untuk melanjutkan.", file=sys.stderr)
                return 1
            key = os.environ.get(args.key_env) if args.key_env else secrets.get_secret(
                "transcriber_api_key")
            if not key and fake:
                key = "fake-key"
            if not key:
                print("API key belum ada. Isi di Pengaturan atau pakai --key-env NAMA_VARIABEL.",
                      file=sys.stderr)
                return 1
            out = ev.run_provider(eng, home, args.stream_id, args.start_ms, args.provider, key)
            print(f"Hasil {args.provider}: {out}")
        elif args.eval_command == "reference":
            folder = ev.eval_dir(home, args.stream_id, args.start_ms)
            target = folder / "reference.txt"
            if target.exists() and not args.timpa:
                print(f"Transkrip acuan sudah ada: {target} (pakai --timpa untuk menulis ulang)",
                      file=sys.stderr)
                return 1
            src = folder / f"{args.source}.json"
            if not src.is_file():
                print(f"Hasil {args.source} belum ada: {src}", file=sys.stderr)
                return 1
            import json

            target.write_text(ev.reference_draft(json.loads(src.read_text(encoding="utf-8"))),
                              encoding="utf-8")
            print(f"Draf transkrip acuan: {target}\nKoreksi berkas ini sesuai audio, lalu "
                  "jalankan `klipin eval score`.")
        elif args.eval_command == "score":
            result = ev.score(home, args.stream_id, args.start_ms)
            for provider, r in result["providers"].items():
                print(f"{provider}: kata perlu diedit {r['edit_pct']}%, "
                      f"pembicara benar {r['speaker_accuracy_pct']}%, "
                      f"bahasa {r['language_detected']} ({r['language_ok']}), "
                      f"{r['elapsed_s']} dtk")
        else:
            report = ev.build_report(eng, home, args.stream_ids)
            folder = home / "eval"
            folder.mkdir(parents=True, exist_ok=True)
            target = folder / f"laporan-{time.strftime('%Y%m%d-%H%M%S')}.md"
            target.write_text(report, encoding="utf-8")
            print(f"Laporan: {target}")
    except (ev.EvalError, TranscriberError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    finally:
        eng.dispose()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="klipin", description="Klipin: livestream ke klip 9:16")
    sub = parser.add_subparsers(dest="command", required=True, metavar="PERINTAH")
    sub.add_parser("start", help="jalankan API + Worker").set_defaults(func=cmd_start)
    api = sub.add_parser("api", help="jalankan API Server saja")
    api.add_argument("--reload", action="store_true", help="muat ulang otomatis (mode dev)")
    api.set_defaults(func=cmd_api)
    sub.add_parser("worker", help="jalankan Worker saja").set_defaults(func=cmd_worker)
    sub.add_parser("doctor", help="cek prasyarat").set_defaults(func=cmd_doctor)
    sub.add_parser("update-ytdlp", help="perbarui yt-dlp").set_defaults(func=cmd_update_ytdlp)
    qa = sub.add_parser("qa-sheet", help="buat kontak sheet & pratinjau 360x640 Klip rendered")
    qa.add_argument("clip_id", type=int, help="ID Klip yang sudah dirender")
    qa.set_defaults(func=cmd_qa_sheet)

    ev = sub.add_parser("eval", help="evaluasi kualitas & A/B transkripsi (T-061, T-062)")
    ev_sub = ev.add_subparsers(dest="eval_command", required=True, metavar="LANGKAH")

    def _slice(p: argparse.ArgumentParser) -> None:
        p.add_argument("stream_id", type=int, help="ID Stream Sumber")
        p.add_argument("--start-ms", type=int, required=True,
                       help="awal potongan 10 menit (milidetik dari awal stream)")

    tr = ev_sub.add_parser("transcribe", help="potong 10 menit & transkripsi oleh satu penyedia")
    _slice(tr)
    tr.add_argument("--provider", required=True, choices=("deepgram", "assemblyai"))
    tr.add_argument("--key-env", help="nama variabel lingkungan berisi API key penyedia ini "
                    "(default: API key di Pengaturan)")
    tr.add_argument("--ya", action="store_true", help="setujui pemanggilan API berbayar")
    ref = ev_sub.add_parser("reference", help="buat draf transkrip acuan untuk dikoreksi")
    _slice(ref)
    ref.add_argument("--source", default="deepgram", choices=("deepgram", "assemblyai"),
                     help="hasil penyedia yang dijadikan draf")
    ref.add_argument("--timpa", action="store_true", help="tulis ulang acuan yang sudah ada")
    sc = ev_sub.add_parser("score", help="bandingkan hasil penyedia dengan transkrip acuan")
    _slice(sc)
    rep = ev_sub.add_parser("report", help="laporan metrik T-062 + hasil A/B")
    rep.add_argument("stream_ids", type=int, nargs="+", help="ID Stream Sumber Set Evaluasi")
    ev.set_defaults(func=cmd_eval)
    return parser


def detach_stdin() -> None:
    """Lepas input terminal: FFmpeg ikut membacanya, dan "q" di sana menghentikan render di tengah jalan."""
    null = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null, 0)
    os.close(null)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    detach_stdin()
    from pydantic import ValidationError

    try:
        return args.func(args)
    except KeyboardInterrupt:
        return 0
    except ValidationError as exc:
        for err in exc.errors():
            print(f"Konfigurasi tidak valid ({err['loc'][0]}): {err['msg']}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
