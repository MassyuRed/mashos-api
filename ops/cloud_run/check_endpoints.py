"""Offline inventory for the Emlis endpoint cutover. No network or env lookups.

Pass one or more --api, --web, --mobile (source) or --bundle (built output)
paths. Pass each release artifact separately with --require-host HOST to require
a literal target host in each --bundle. Exit 0 means no old markers, 1 means
review matches / missing target, 2 means incomplete scan or invalid arguments.

Reports include comments, docs, inactive fallbacks and fixtures. No source
content, input paths, URL values, arbitrary identifiers or archive names are
printed. Unknown files get a SHA256 prefix of the relative POSIX path. This
cannot detect computed URLs or guarantee actual runtime routing.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import struct
import zipfile
import zlib

ENV = (
    "MASHOS_PUBLIC_API_BASE_URL", "MASHOS_API_BASE_URL", "NEXT_PUBLIC_EMLIS_API_URL",
    "EXPO_PUBLIC_API_BASE_URL", "EXPO_PUBLIC_PIECE_API_URL",
    "EXPO_PUBLIC_ANALYSIS_API_URL", "EXPO_PUBLIC_MYMODEL_API_URL",
    "MASHOS_BASE_URL", "API_BASE_URL", "MYMODEL_CORS_ORIGINS",
    "EMLIS_STRIPE_WEB_ORIGIN", "COCOLON_IAP_GOOGLE_PUBSUB_AUDIENCE",
    "RENDER_EXTERNAL_URL",
)
NAMES = re.compile(rb"\b(?:" + b"|".join(key.encode() for key in ENV) + rb")\b")
SOURCE = set((".py .js .ts .tsx .jsx .mjs .cjs .json .yml .yaml .md .mdx .html "
              ".swift .kt .java .m .mm .xml .gradle .plist .sh .sql .toml .conf "
              ".properties .ini .xcconfig .txt .example .env").split())
SKIP = {".git", ".venv", "venv", "node_modules", "__pycache__", "Pods", ".gradle"}
ARCHIVES = {".aab", ".apk", ".ipa", ".zip"}
# Only these known public paths are echoed. Never log supplied path strings.
KNOWN = {
    "app/app/client.ts", "app/app/layout.tsx", "app/u/public-profile.ts",
    "app/u/[friend_code]/page.tsx", "app/u/[friend_code]/opengraph-image.tsx",
    "app/privacy/page.tsx", "lib/compat/legacyWireContracts.js", "lib/apiClient.js",
    "lib/iap/iapService.js", "lib/iap/iapConfig.js", "babel.config.js",
    "metro.config.js", "scripts/mashos_cron_runner.py",
    "ai/services/ai_inference/app.py", "ai/services/ai_inference/api_stripe_web.py",
    "ai/services/ai_inference/subscription_webhooks.py",
}
CHUNK = 256 * 1024
ARCHIVE_LIMIT = 1024 ** 3
HBC_MAGIC = bytes.fromhex("c61fbc03c103191f")


def label(relative):
    if relative in KNOWN:
        return relative
    return "file-" + hashlib.sha256(os.fsencode(relative)).hexdigest()[:12]


def hermes_origin(data, expected):
    """Inspect exact HTTPS origins in RN 0.77's Hermes v96 string table.

    Hermes shares substrings and concatenates unrelated strings without
    delimiters. A raw word boundary can reject an exact host or match a
    host assembled from adjacent strings that the application never uses.
    """
    if (len(data) < 148 or struct.unpack_from("<I", data, 8)[0] != 96
            or struct.unpack_from("<I", data, 32)[0] != len(data)
            or hashlib.sha1(memoryview(data)[:-20]).digest() != data[-20:]):
        raise ValueError
    funcs, kinds, ids, strings, oversized, size = struct.unpack_from("<6I", data, 40)
    table = 128 + 16 * funcs + 4 * (kinds + ids)
    overflow = table + 4 * strings
    storage = overflow + 8 * oversized
    if strings > 500000 or storage + size > len(data) - 20:
        raise ValueError
    found = False
    for pos in range(table, overflow, 4):
        entry, = struct.unpack_from("<I", data, pos)
        offset, length = (entry >> 1) & 0x7fffff, entry >> 24
        if length == 255:
            if offset >= oversized:
                raise ValueError
            offset, length = struct.unpack_from("<II", data, overflow + 8 * offset)
        end = offset + length * (1 + (entry & 1))
        if end > size:
            raise ValueError
        if 8 < length <= 261:
            value = data[storage + offset:storage + end]
            if entry & 1:
                if any(value[1::2]):
                    continue
                value = value[::2]
            value = value.lower()
            if value.startswith(b"https://") and expected.fullmatch(value, 8):
                found = True
    return found


def inspect(stream, expected):
    names, legacy, target, tail = set(), False, False, b""
    nonempty, start = False, 0
    hbc = None
    while True:
        block = stream.read(CHUNK)
        if not nonempty and expected is not None and block.startswith(HBC_MAGIC):
            hbc = bytearray()
        if hbc is not None:
            if len(hbc) + len(block) > 32 * 1024 ** 2:
                raise ValueError
            hbc.extend(block)
        nonempty |= bool(block)
        # Also catch literal domains in Hermes strings and UTF-16 assets.
        data = tail + block.replace(b"\x00", b"")
        # Defer a match at the block boundary until we know its next byte.
        names.update(m.group().decode("ascii") for m in NAMES.finditer(data, start)
                     if not block or m.end() < len(data))
        lower = data.lower()
        legacy |= b"onrender.com" in lower
        if expected is not None and hbc is None:
            match = expected.search(lower, start)
            target |= bool(match and (not block or match.end() < len(data)))
        if not block:
            break
        if len(data) > 512:
            start = 1  # Keep a byte of context for the left host boundary.
        tail = data[-512:]
    if hbc is not None:
        target = hermes_origin(hbc, expected)
    return names, legacy, target, nonempty


def files(root, bundle):
    if root.is_symlink():
        raise ValueError
    if root.is_file():
        yield root, root.name
        return

    def fail(error):
        raise error

    for directory, folders, names in os.walk(root, onerror=fail):
        folders[:] = sorted(set(folders) - SKIP - (set() if bundle else {".next"}))
        base = Path(directory)
        if any((base / folder).is_symlink() for folder in folders):
            raise ValueError
        for name in sorted(names):
            path = base / name
            relative = path.relative_to(root).as_posix()
            if not bundle:
                if relative in {"ops/cloud_run/check_endpoints.py",
                                "ops/cloud_run/tests/test_endpoints.py"}:
                    continue
                if not (path.suffix.lower() in SOURCE or name.startswith((".env", "Dockerfile"))):
                    continue
            if path.is_symlink() or not path.is_file():
                raise ValueError
            yield path, relative


def scan(root, bundle, expected):
    count, target, matches, nonempty = 0, False, [], False
    found = set()

    def add(stream, relative):
        nonlocal count, target, nonempty
        names, legacy, present, has_bytes = inspect(stream, expected)
        count += 1
        nonempty |= has_bytes
        found.update(names)
        target |= present
        if legacy or "RENDER_EXTERNAL_URL" in names:
            matches.append(dict(file=label(relative), old_host=legacy,
                                render_env="RENDER_EXTERNAL_URL" in names))

    for path, relative in files(root, bundle):
        if bundle and path.suffix.lower() in ARCHIVES:
            with zipfile.ZipFile(path) as archive:
                items = archive.infolist()
                if sum(item.file_size for item in items) > ARCHIVE_LIMIT:
                    raise ValueError
                for item in items:
                    if item.is_dir():
                        continue
                    if (stat.S_ISLNK(item.external_attr >> 16)
                            or Path(item.filename).suffix.lower() in ARCHIVES):
                        raise ValueError
                    with archive.open(item) as stream:
                        add(stream, relative + "!" + item.filename)
        elif bundle and path.suffix.lower() in {".gz", ".br", ".xz", ".7z", ".tar"}:
            raise ValueError
        else:
            with path.open("rb") as stream:
                add(stream, relative)
    if not nonempty:
        raise ValueError
    return dict(scanned=count, url_names=sorted(found), legacy=matches,
                expected_host_found=target if expected else None)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse normally echoes invalid options, which could contain a URL.
        super().error("Invalid arguments. Use --help for usage.")


def main(argv=None):
    parser = Parser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    groups = ("api", "web", "mobile", "bundle")
    for group in groups:
        parser.add_argument("--" + group, action="append", type=Path, default=[])
    parser.add_argument("--require-host", help="Expected DNS hostname for each --bundle")
    args = parser.parse_args(argv)
    if not any(getattr(args, k) for k in groups):
        parser.error("No inputs")
    expected = None
    if args.require_host is not None:
        host = args.require_host.lower()
        if (not args.bundle or len(host) > 253 or "." not in host or any(
                not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", s)
                for s in host.split("."))):
            parser.error("Invalid host")
        expected = re.compile(rb"(?<![a-z0-9.-])" + re.escape(host.encode("ascii"))
                              + rb"(?![a-z0-9.-])")
    result = 0
    for group in groups:
        for index, root in enumerate(getattr(args, group), 1):
            try:
                report = scan(root, group == "bundle", expected if group == "bundle" else None)
                if report["legacy"] or report["expected_host_found"] is False:
                    result = max(result, 1)
            except (OSError, ValueError, RuntimeError, EOFError, zipfile.BadZipFile, zlib.error):
                report = {"error": "unreadable, empty or unsupported input"}
                result = 2
            print(json.dumps(dict(group=group, index=index, **report), sort_keys=True))
    return result


if __name__ == "__main__":
    raise SystemExit(main())
