#!/usr/bin/env python3
"""
chleoz.py

SpyHackerz.org için tasarlanmış profesyonel Google Dork araç seti:
- Tekli veya toplu Dork tanımı
- JSON/CSV/TSV raporlama
- Dosya tabanlı batch işleme
- Config desteği
- Çoklu arama motoru desteği
- Proxy / Tor desteği
- Önizleme, fetch ve sonuç özetleme
"""

import argparse
import concurrent.futures
import csv
import json
import logging
import random
import re
import shlex
import shutil
import subprocess
import sys
import time
import webbrowser
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import quote_plus

try:
    import yaml
    YAML_AVAILABLE = True
except ImportError:
    YAML_AVAILABLE = False

try:
    import requests
    REQUESTS_AVAILABLE = True
except ImportError:
    REQUESTS_AVAILABLE = False

SEARCH_PROVIDERS: Dict[str, str] = {
    "google": "https://www.google.com/search?q={query}",
    "bing": "https://www.bing.com/search?q={query}",
    "duckduckgo": "https://duckduckgo.com/?q={query}",
}
USER_AGENTS: List[str] = [
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Safari/605.1.15",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:129.0) Gecko/20100101 Firefox/129.0",
]
DEFAULT_CONFIG_PATHS = [Path.home() / ".dorkrc", Path.home() / ".dork.yaml", Path.home() / ".dork.json"]
DEFAULT_BATCH_CONCURRENCY = 4
DEFAULT_REQUEST_TIMEOUT = 10
VERSION = "1.3.0"


@dataclass
class DorkDefinition:
    name: Optional[str] = None
    terms: List[str] = field(default_factory=list)
    exclude: List[str] = field(default_factory=list)
    site: Optional[str] = None
    filetype: Optional[str] = None
    intitle: Optional[str] = None
    allintitle: Optional[str] = None
    inurl: Optional[str] = None
    allinurl: Optional[str] = None
    intext: Optional[str] = None
    allintext: Optional[str] = None
    exact: Optional[str] = None
    notes: Optional[str] = None


@dataclass
class DorkResult:
    name: Optional[str]
    query: str
    url: str
    provider: str
    opened: bool
    copied: bool
    fetched: bool
    fetch_status: Optional[int]
    fetch_title: Optional[str]
    notes: Optional[str]
    timestamp: str


def create_argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Google Dork araç seti: tekli veya toplu dork üretimi, raporlama ve önizleme."
        ),
        formatter_class=argparse.RawTextHelpFormatter,
        epilog=(
            "Örnekler:\n"
            "  python chleoz.py login admin -s example.com -f pdf -O results.tsv\n"
            "  python chleoz.py --exact 'index of' --inurl admin --open\n"
            "  python chleoz.py --batch-file dorks.json --output-file results.json --output-format json\n"
            "  python chleoz.py --config ~/.dork.yaml --preview\n"
        ),
    )

    parser.add_argument("query", nargs="*", help="Temel dork kelimeleri veya ifadeler.")
    parser.add_argument("-s", "--site", help="site: filtre değeri, örn: example.com")
    parser.add_argument("-f", "--filetype", help="filetype: filtre değeri, örn: pdf")
    parser.add_argument("-t", "--intitle", help="intitle: filtre değeri")
    parser.add_argument("--allintitle", help="allintitle: filtre değeri")
    parser.add_argument("-u", "--inurl", help="inurl: filtre değeri")
    parser.add_argument("--allinurl", help="allinurl: filtre değeri")
    parser.add_argument("-x", "--intext", help="intext: filtre değeri")
    parser.add_argument("--allintext", help="allintext: filtre değeri")
    parser.add_argument("-e", "--exact", help="Tam eşleşme araması için ifade")
    parser.add_argument("-n", "--exclude", action="append", default=[], help="Aramadan hariç tutulacak kelime. Birden fazla kullanabilirsiniz.")
    parser.add_argument("-o", "--open", action="store_true", dest="open_browser", help="Oluşan aramayı varsayılan tarayıcıda aç.")
    parser.add_argument("-c", "--copy", action="store_true", help="Oluşan URL'yi panoya kopyala.")
    parser.add_argument("--preview", action="store_true", help="Sadece sorgu ve URL önizlemesini göster.")
    parser.add_argument("--provider", choices=list(SEARCH_PROVIDERS), default=None, help="Arama motoru sağlayıcısı.")
    parser.add_argument("--proxy", help="HTTP/HTTPS proxy adresi, örn: http://127.0.0.1:8080")
    parser.add_argument("--tor", action="store_true", help="Tor üzerinden istek yapmaya çalışır (127.0.0.1:9050).")
    parser.add_argument("--fetch", action="store_true", help="Oluşturulan URL'yi HTTP isteği ile test et ve sayfa başlığını al.")
    parser.add_argument("--delay", type=float, default=0.0, help="Batch sırasında her arama arasında bekleme süresi (saniye).")
    parser.add_argument("--timeout", type=int, default=DEFAULT_REQUEST_TIMEOUT, help="HTTP isteği için zaman aşımı (saniye).")
    parser.add_argument("--batch-concurrency", type=int, default=1, help="Batch fetch işlemi için eşzamanlı işçi sayısı.")
    parser.add_argument("--dedupe", action="store_true", help="Tekrarlanan sorguları batch işleminden önce çıkar.")
    parser.add_argument("--random-agent", action="store_true", help="Fetch için rastgele User-Agent kullan.")
    parser.add_argument("--safe-mode", action="store_true", help="Daha yavaş ama daha az engellenme riskiyle çalışır.")
    parser.add_argument("--quiet", action="store_true", help="Sadece hata ve önemli bilgileri göster.")
    parser.add_argument("--batch-file", "-b", help="Batch veya yapılandırma dosyası. JSON/YAML/plain desteklenir.")
    parser.add_argument("--batch-format", choices=["auto", "plain", "json", "yaml"], default="auto", help="Batch dosyası biçimini belirtin.")
    parser.add_argument("--output-file", "-O", help="Sonuçları kaydedecek dosya yolu.")
    parser.add_argument("--output-only-urls", "--url-only", action="store_true", dest="output_only_urls", help="Çıktıda yalnızca URL'leri kaydet.")
    parser.add_argument("--output-format", choices=["tsv", "csv", "json"], default="tsv", help="Kaydedilecek çıktı formatı.")
    parser.add_argument("--config", help="Açık bir config dosyası kullan. Varsayılan: ~/.dorkrc, ~/.dork.yaml, ~/.dork.json")
    parser.add_argument("--verbose", action="store_true", help="Detaylı işlem günlükleri göster.")
    parser.add_argument("--version", action="version", version=VERSION)
    return parser


def expand_path(path: Optional[str]) -> Optional[Path]:
    return Path(path).expanduser() if path else None


def load_config_file(config_path: Path) -> Dict[str, Any]:
    text = config_path.read_text(encoding="utf-8")
    suffix = config_path.suffix.lower()
    if suffix in {".yaml", ".yml"}:
        if not YAML_AVAILABLE:
            raise RuntimeError("YAML desteği için PyYAML kurulmalıdır.")
        return yaml.safe_load(text) or {}
    if suffix == ".json":
        return json.loads(text)
    if suffix in {".rc", ""}:
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            if YAML_AVAILABLE:
                return yaml.safe_load(text) or {}
            raise
    raise ValueError(f"Desteklenmeyen config formatı: {suffix}")


def find_config_file(provided: Optional[str]) -> Optional[Path]:
    if provided:
        path = Path(provided).expanduser()
        return path if path.exists() else None
    for candidate in DEFAULT_CONFIG_PATHS:
        if candidate.exists():
            return candidate
    return None


def apply_settings(args: argparse.Namespace, config: Dict[str, Any]) -> Dict[str, Any]:
    settings: Dict[str, Any] = {}
    settings["provider"] = args.provider or config.get("provider") or "google"
    settings["proxy"] = args.proxy or config.get("proxy")
    settings["tor"] = args.tor or config.get("tor", False)
    settings["open_browser"] = args.open_browser or config.get("open_browser", False)
    settings["copy"] = args.copy or config.get("copy", False)
    settings["preview"] = args.preview or config.get("preview", False)
    settings["fetch"] = args.fetch or config.get("fetch", False)
    settings["batch_file"] = args.batch_file or config.get("batch_file")
    settings["batch_format"] = args.batch_format if args.batch_format != "auto" else config.get("batch_format", "auto")
    settings["output_file"] = args.output_file or config.get("output_file")
    settings["output_format"] = args.output_format or config.get("output_format", "tsv")
    settings["config_path"] = args.config or config.get("config_path")
    settings["delay"] = float(args.delay if args.delay is not None else config.get("delay", 0.0))
    settings["timeout"] = int(args.timeout if args.timeout is not None else config.get("timeout", DEFAULT_REQUEST_TIMEOUT))
    settings["batch_concurrency"] = max(1, int(args.batch_concurrency if args.batch_concurrency is not None else config.get("batch_concurrency", 1)))
    settings["dedupe"] = args.dedupe or config.get("dedupe", False)
    settings["random_agent"] = args.random_agent or config.get("random_agent", False)
    settings["safe_mode"] = args.safe_mode or config.get("safe_mode", False)
    settings["quiet"] = args.quiet or config.get("quiet", False)
    settings["verbose"] = args.verbose
    settings["output_only_urls"] = args.output_only_urls
    if settings["safe_mode"]:
        settings["delay"] = max(settings["delay"], 5.0)
        settings["random_agent"] = True
    return settings


def dork_definition_from_args(args: argparse.Namespace, name: Optional[str] = None, notes: Optional[str] = None) -> DorkDefinition:
    return DorkDefinition(
        name=name,
        terms=[term for term in (args.query or []) if term],
        exclude=args.exclude,
        site=args.site,
        filetype=args.filetype,
        intitle=args.intitle,
        allintitle=args.allintitle,
        inurl=args.inurl,
        allinurl=args.allinurl,
        intext=args.intext,
        allintext=args.allintext,
        exact=args.exact,
        notes=notes,
    )


def create_batch_argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("query", nargs="*", help="Temel dork kelimeleri veya ifadeler.")
    parser.add_argument("-s", "--site", help="site: filtre değeri, örn: example.com")
    parser.add_argument("-f", "--filetype", help="filetype: filtre değeri, örn: pdf")
    parser.add_argument("-t", "--intitle", help="intitle: filtre değeri")
    parser.add_argument("--allintitle", help="allintitle: filtre değeri")
    parser.add_argument("-u", "--inurl", help="inurl: filtre değeri")
    parser.add_argument("--allinurl", help="allinurl: filtre değeri")
    parser.add_argument("-x", "--intext", help="intext: filtre değeri")
    parser.add_argument("--allintext", help="allintext: filtre değeri")
    parser.add_argument("-e", "--exact", help="Tam eşleşme araması için ifade")
    parser.add_argument("-n", "--exclude", action="append", default=[], help="Aramadan hariç tutulacak kelime. Birden fazla kullanabilirsiniz.")
    return parser


def parse_plain_line(line: str, source: str) -> DorkDefinition:
    parser = create_batch_argument_parser()
    args = parser.parse_args(shlex.split(line))
    return dork_definition_from_args(args, name=source)


def load_plain_batch(path: Path) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    with path.open("r", encoding="utf-8") as handle:
        for line_number, raw_line in enumerate(handle, start=1):
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            items.append({"line": line, "source": f"line {line_number}"})
    return items


def load_json_batch(path: Path) -> List[Dict[str, Any]]:
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if isinstance(data, dict):
        data = [data]
    if not isinstance(data, list):
        raise ValueError("JSON batch dosyası liste veya nesne listesi olmalıdır.")
    return [{"item": item} for item in data]


def load_yaml_batch(path: Path) -> List[Dict[str, Any]]:
    if not YAML_AVAILABLE:
        raise RuntimeError("YAML desteği için PyYAML kurulmalıdır.")
    with path.open("r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle)
    if isinstance(data, dict):
        data = [data]
    if not isinstance(data, list):
        raise ValueError("YAML batch dosyası liste veya nesne listesi olmalıdır.")
    return [{"item": item} for item in data]


def normalize_string_list(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple)):
        return [str(item) for item in value if item is not None]
    return [str(value)]


def parse_structured_batch_item(item: Any) -> DorkDefinition:
    if isinstance(item, str):
        return parse_plain_line(item, source="structured item")
    if not isinstance(item, dict):
        raise ValueError("Batch öğesi dize veya nesne olmalıdır.")

    terms = normalize_string_list(item.get("terms") or item.get("query"))
    exclude = normalize_string_list(item.get("exclude"))

    return DorkDefinition(
        name=item.get("name"),
        terms=terms,
        exclude=exclude,
        site=item.get("site"),
        filetype=item.get("filetype"),
        intitle=item.get("intitle"),
        allintitle=item.get("allintitle"),
        inurl=item.get("inurl"),
        allinurl=item.get("allinurl"),
        intext=item.get("intext"),
        allintext=item.get("allintext"),
        exact=item.get("exact"),
        notes=item.get("notes"),
    )


def load_batch_definitions(path: Path, batch_format: str) -> List[DorkDefinition]:
    if batch_format == "auto":
        suffix = path.suffix.lower()
        if suffix in {".json"}:
            batch_format = "json"
        elif suffix in {".yaml", ".yml"}:
            batch_format = "yaml"
        else:
            batch_format = "plain"

    definitions: List[DorkDefinition] = []
    if batch_format == "plain":
        lines = load_plain_batch(path)
        for item in lines:
            try:
                definitions.append(parse_plain_line(item["line"], item["source"]))
            except Exception as exc:
                logging.warning("Batch satırı %s işlenemedi: %s", item["source"], exc)
        return definitions

    if batch_format == "json":
        items = load_json_batch(path)
        for entry in items:
            try:
                definitions.append(parse_structured_batch_item(entry["item"]))
            except Exception as exc:
                logging.warning("JSON batch öğesi işlenemedi: %s", exc)
        return definitions

    if batch_format == "yaml":
        items = load_yaml_batch(path)
        for entry in items:
            try:
                definitions.append(parse_structured_batch_item(entry["item"]))
            except Exception as exc:
                logging.warning("YAML batch öğesi işlenemedi: %s", exc)
        return definitions

    raise ValueError(f"Bilinmeyen batch formatı: {batch_format}")


def build_dork_query(definition: DorkDefinition) -> str:
    parts: List[str] = []
    parts.extend(definition.terms or [])
    if definition.exact:
        parts.append(f'"{definition.exact}"')
    if definition.site:
        parts.append(f"site:{definition.site}")
    if definition.filetype:
        parts.append(f"filetype:{definition.filetype}")
    if definition.intitle:
        parts.append(f"intitle:{definition.intitle}")
    if definition.allintitle:
        parts.append(f"allintitle:{definition.allintitle}")
    if definition.inurl:
        parts.append(f"inurl:{definition.inurl}")
    if definition.allinurl:
        parts.append(f"allinurl:{definition.allinurl}")
    if definition.intext:
        parts.append(f"intext:{definition.intext}")
    if definition.allintext:
        parts.append(f"allintext:{definition.allintext}")
    for term in definition.exclude or []:
        if term:
            parts.append(f"-{term}")
    return " ".join(parts).strip()


def build_search_url(query: str, provider: str) -> str:
    template = SEARCH_PROVIDERS.get(provider, SEARCH_PROVIDERS["google"])
    return template.format(query=quote_plus(query))


def copy_to_clipboard(text: str) -> bool:
    if shutil.which("pbcopy"):
        process = subprocess.Popen(["pbcopy"], stdin=subprocess.PIPE)
        process.communicate(text.encode("utf-8"))
        return process.returncode == 0
    if shutil.which("xclip"):
        process = subprocess.Popen(["xclip", "-selection", "clipboard"], stdin=subprocess.PIPE)
        process.communicate(text.encode("utf-8"))
        return process.returncode == 0
    if shutil.which("clip"):
        process = subprocess.Popen(["clip"], stdin=subprocess.PIPE)
        process.communicate(text.encode("utf-8"))
        return process.returncode == 0
    return False


def build_proxy_settings(proxy: Optional[str], use_tor: bool) -> Optional[Dict[str, str]]:
    if use_tor:
        return {"http": "socks5h://127.0.0.1:9050", "https": "socks5h://127.0.0.1:9050"}
    if proxy:
        return {"http": proxy, "https": proxy}
    return None


def build_user_agent(randomize: bool = False) -> str:
    if randomize:
        return random.choice(USER_AGENTS)
    return USER_AGENTS[0]


def build_request_headers(randomize: bool = False) -> Dict[str, str]:
    user_agent = build_user_agent(randomize)
    return {
        "User-Agent": user_agent,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9,tr;q=0.8",
        "Cache-Control": "no-cache",
        "Pragma": "no-cache",
        "Connection": "keep-alive",
    }


def deduplicate_definitions(definitions: List[DorkDefinition]) -> List[DorkDefinition]:
    unique: Dict[str, DorkDefinition] = {}
    for definition in definitions:
        query = build_dork_query(definition)
        if query not in unique:
            unique[query] = definition
    return list(unique.values())


def fetch_url(url: str, proxies: Optional[Dict[str, str]] = None, timeout: int = DEFAULT_REQUEST_TIMEOUT, headers: Optional[Dict[str, str]] = None) -> Tuple[int, Optional[str]]:
    request_headers = headers or build_request_headers(True)
    if REQUESTS_AVAILABLE:
        try:
            response = requests.get(url, proxies=proxies, timeout=timeout, headers=request_headers)
            title = extract_title(response.text)
            return response.status_code, title
        except requests.RequestException:
            return -1, None
    try:
        import urllib.request
        request = urllib.request.Request(url, headers=request_headers)
        if proxies:
            proxy_handler = urllib.request.ProxyHandler(proxies)
            opener = urllib.request.build_opener(proxy_handler)
            response = opener.open(request, timeout=timeout)
        else:
            response = urllib.request.urlopen(request, timeout=timeout)
        content = response.read(16384).decode("utf-8", errors="ignore")
        title = extract_title(content)
        return response.getcode(), title
    except Exception:
        return -1, None


def extract_title(html: str) -> Optional[str]:
    match = re.search(r"<title>(.*?)</title>", html, re.IGNORECASE | re.DOTALL)
    if match:
        return match.group(1).strip()
    return None


def summarize_results(results: List[DorkResult]) -> None:
    if not results:
        logging.info("Hiç sonuç üretilmedi.")
        return
    total = len(results)
    duplicates = len(results) - len({result.query for result in results})
    providers: Dict[str, int] = {}
    for result in results:
        providers[result.provider] = providers.get(result.provider, 0) + 1
    logging.info("--- Özet ---")
    logging.info("Toplam dork: %d", total)
    logging.info("Aynı sorgudan gelen tekrar: %d", duplicates)
    for provider, count in providers.items():
        logging.info("%s: %d", provider, count)


def write_results(output_path: Path, results: Iterable[DorkResult], output_format: str, output_only_urls: bool = False) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if output_only_urls:
        with output_path.open("a", encoding="utf-8", newline="") as handle:
            for result in results:
                handle.write(result.url + "\n")
        return

    if output_format == "json":
        existing: List[Dict[str, Any]] = []
        if output_path.exists():
            try:
                existing = json.loads(output_path.read_text(encoding="utf-8")) or []
            except Exception:
                existing = []
        output_path.write_text(json.dumps(existing + [asdict(result) for result in results], indent=2, ensure_ascii=False), encoding="utf-8")
        return

    delimiter = "," if output_format == "csv" else "\t"
    fieldnames = ["timestamp", "name", "query", "url", "provider", "opened", "copied", "fetched", "fetch_status", "fetch_title", "notes"]
    file_exists = output_path.exists()
    with output_path.open("a", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, delimiter=delimiter)
        if not file_exists:
            writer.writeheader()
        for result in results:
            writer.writerow({
                "timestamp": result.timestamp,
                "name": result.name or "",
                "query": result.query,
                "url": result.url,
                "provider": result.provider,
                "opened": str(result.opened),
                "copied": str(result.copied),
                "fetched": str(result.fetched),
                "fetch_status": result.fetch_status or "",
                "fetch_title": result.fetch_title or "",
                "notes": result.notes or "",
            })


def process_definition(
    definition: DorkDefinition,
    provider: str,
    open_browser: bool,
    copy: bool,
    preview: bool,
    fetch: bool,
    proxies: Optional[Dict[str, str]],
    headers: Optional[Dict[str, str]] = None,
    delay: float = 0.0,
    timeout: int = DEFAULT_REQUEST_TIMEOUT,
) -> DorkResult:
    query = build_dork_query(definition)
    if not query:
        raise ValueError("En az bir arama terimi veya dork filtresi belirtmelisiniz.")
    url = build_search_url(query, provider)
    opened = False
    copied = False
    fetched = False
    fetch_status = None
    fetch_title = None

    logging.info("---")
    if definition.name:
        logging.info("Ad: %s", definition.name)
    if definition.notes:
        logging.info("Notlar: %s", definition.notes)
    logging.info("Dork sorgusu: %s", query)
    logging.info("URL: %s", url)
    logging.info("Sağlayıcı: %s", provider)

    if not preview and open_browser:
        webbrowser.open(url)
        opened = True

    if not preview and copy:
        copied = copy_to_clipboard(url)
        if copied:
            logging.info("URL panoya kopyalandı.")
        else:
            logging.warning("Panoya kopyalanamadı. pbcopy/xclip/clip yüklü olduğundan emin olun.")

    if not preview and fetch:
        if delay and delay > 0:
            logging.debug("Fetch öncesi bekleniyor: %.2f saniye", delay)
            time.sleep(delay)
        fetch_status, fetch_title = fetch_url(url, proxies=proxies, timeout=timeout, headers=headers)
        fetched = True
        logging.info("Fetch durumu: %s", fetch_status)
        if fetch_title:
            logging.info("Sayfa başlığı: %s", fetch_title)

    return DorkResult(
        name=definition.name,
        query=query,
        url=url,
        provider=provider,
        opened=opened,
        copied=copied,
        fetched=fetched,
        fetch_status=fetch_status,
        fetch_title=fetch_title,
        notes=definition.notes,
        timestamp=datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z'),
    )


def main() -> None:
    parser = create_argument_parser()
    args = parser.parse_args()
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(message)s")

    config_path = find_config_file(args.config)
    config: Dict[str, Any] = {}
    if config_path:
        try:
            config = load_config_file(config_path)
            logging.debug("Yapılandırma yüklendi: %s", config_path)
        except Exception as exc:
            logging.error("Config dosyası okunamadı: %s", exc)
            sys.exit(1)

    settings = apply_settings(args, config)
    provider = settings["provider"]
    proxies = build_proxy_settings(settings["proxy"], settings["tor"])

    if settings["batch_file"]:
        batch_path = expand_path(settings["batch_file"])
        if batch_path is None or not batch_path.exists():
            logging.error("Batch dosyası bulunamadı: %s", settings["batch_file"])
            sys.exit(1)
        try:
            definitions = load_batch_definitions(batch_path, settings["batch_format"])
        except Exception as exc:
            logging.error("Batch dosyası yüklenirken hata: %s", exc)
            sys.exit(1)
        if not definitions:
            logging.error("Batch dosyası boş veya geçerli bir tanım içermiyor.")
            sys.exit(1)

        if settings["dedupe"]:
            definitions = deduplicate_definitions(definitions)

        if settings["fetch"]:
            request_headers = None if settings["random_agent"] else build_request_headers(False)
        else:
            request_headers = None
        results: List[DorkResult] = []

        can_parallel = (
            settings["fetch"]
            and settings["batch_concurrency"] > 1
            and not settings["open_browser"]
            and not settings["copy"]
        )

        if can_parallel:
            logging.debug("Paralel batch işleme: %d işçi", settings["batch_concurrency"])
            with concurrent.futures.ThreadPoolExecutor(max_workers=settings["batch_concurrency"]) as executor:
                futures = [
                    executor.submit(
                        process_definition,
                        definition,
                        provider=provider,
                        open_browser=settings["open_browser"],
                        copy=settings["copy"],
                        preview=settings["preview"],
                        fetch=settings["fetch"],
                        proxies=proxies,
                        headers=request_headers,
                        delay=settings["delay"],
                        timeout=settings["timeout"],
                    )
                    for definition in definitions
                ]
                for future in concurrent.futures.as_completed(futures):
                    try:
                        results.append(future.result())
                    except Exception as exc:
                        logging.warning("Bir tanım işlenemedi: %s", exc)
        else:
            for index, definition in enumerate(definitions):
                try:
                    result = process_definition(
                        definition,
                        provider=provider,
                        open_browser=settings["open_browser"],
                        copy=settings["copy"],
                        preview=settings["preview"],
                        fetch=settings["fetch"],
                        proxies=proxies,
                        headers=request_headers,
                        delay=settings["delay"],
                        timeout=settings["timeout"],
                    )
                    results.append(result)
                except Exception as exc:
                    logging.warning("Bir tanım işlenemedi: %s", exc)
                    continue

        summarize_results(results)
        if settings["output_file"]:
            output_path = expand_path(settings["output_file"])
            write_results(output_path, results, settings["output_format"], settings["output_only_urls"])
            logging.info("Sonuçlar kaydedildi: %s", output_path)
        return

    definition = dork_definition_from_args(args)
    request_headers = build_request_headers(settings["random_agent"]) if settings["fetch"] else None
    try:
        result = process_definition(
            definition,
            provider=provider,
            open_browser=settings["open_browser"],
            copy=settings["copy"],
            preview=settings["preview"],
            fetch=settings["fetch"],
            proxies=proxies,
            headers=request_headers,
            delay=settings["delay"],
            timeout=settings["timeout"],
        )
    except Exception as exc:
        logging.error("Hata: %s", exc)
        sys.exit(1)

    summarize_results([result])
    if settings["output_file"]:
        output_path = expand_path(settings["output_file"])
        write_results(output_path, [result], settings["output_format"], settings["output_only_urls"])
        logging.info("Sonuç kaydedildi: %s", output_path)


if __name__ == "__main__":
    main()
