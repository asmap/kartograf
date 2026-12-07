from datetime import timedelta
from html.parser import HTMLParser
from pathlib import Path
import gzip
import shutil
import sys

import requests

from kartograf.timed import timed
from kartograf.util import calculate_sha256

# Routeviews Prefix to AS mappings Dataset for IPv4 and IPv6
# https://www.caida.org/catalog/datasets/routeviews-prefix2as/
PFX2AS_V4 = "https://publicdata.caida.org/datasets/routing/routeviews-prefix2as/"
PFX2AS_V6 = "https://publicdata.caida.org/datasets/routing/routeviews6-prefix2as/"


class _HrefCollector(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hrefs = []

    def handle_starttag(self, tag, attrs):
        if tag != "a":
            return
        for name, value in attrs:
            if name == "href" and value is not None:
                self.hrefs.append(value)


def find_latest_pfx2as(listing_html):
    """
    The CAIDA listing is sorted by file name, which embeds the date, so the
    last .pfx2as.gz link is the most recent file.
    """
    parser = _HrefCollector()
    parser.feed(listing_html)

    latest = ""
    for link in parser.hrefs:
        if link.endswith(".pfx2as.gz"):
            latest = link

    return latest


def latest_link(base, epoch_datetime):
    ym = year_and_month(epoch_datetime)
    url = base + ym

    try:
        response = requests.get(url, timeout=600)
        response.raise_for_status()
    except requests.exceptions.HTTPError:
        print(f"The page at {url} couldn't be fetched. "
              f"Trying the previous month.")

        last_month = epoch_datetime - timedelta(days=epoch_datetime.day)
        ym = year_and_month(last_month)
        url = base + ym

        try:
            response = requests.get(url, timeout=600)
            response.raise_for_status()
        except requests.exceptions.HTTPError:
            print(f"The page at {url} couldn't be fetched. "
                  f"Download of Routeviews pfx2as data failed.")
            sys.exit()

    return url + find_latest_pfx2as(response.text)


def year_and_month(now):
    year = now.year
    month = str(now.month).zfill(2)
    return f'{year}/{month}/'


def download(url, file):
    print(f'Downloading from {url}')

    with requests.get(url, stream=True, timeout=300) as response:
        response.raise_for_status()
        with open(file, 'wb') as gz:
            for chunk in response.iter_content(chunk_size=8192):
                gz.write(chunk)


def extract(file, context):
    gz_file = Path(context.data_dir_collectors) / (file + ".gz")
    file = Path(context.out_dir_collectors) / file

    print(f'Extracting {gz_file.name}')
    with gzip.open(gz_file, 'rb') as f_in:
        with open(file, 'wb') as f_out:
            shutil.copyfileobj(f_in, f_out)

    with open(file, "r") as read:
        lines = read.readlines()

    with open(file, "w") as write:
        for line in lines:
            fragments = line.strip().split()
            formatted = f'{fragments[0]}/{fragments[1]} AS{fragments[2]}'
            write.write(formatted + '\n')


def resolve_routeviews_urls(context):
    """Resolve RouteViews download URLs for this epoch."""
    epoch_dt = context.epoch_datetime
    context.routeviews_v4_url = latest_link(PFX2AS_V4, epoch_dt)
    context.routeviews_v6_url = latest_link(PFX2AS_V6, epoch_dt)
    print(f"Resolved RouteViews URLs:\n  v4: {context.routeviews_v4_url}"
          f"\n  v6: {context.routeviews_v6_url}")


@timed
def fetch_routeviews_pfx2as(context):
    path = Path(context.data_dir_collectors)
    v4_file_gz = path / "routeviews_pfx2asn_ip4.txt.gz"
    v6_file_gz = path / "routeviews_pfx2asn_ip6.txt.gz"

    download(context.routeviews_v4_url, v4_file_gz)
    print(f"Downloaded {v4_file_gz.name}, file hash: {calculate_sha256(v4_file_gz)}")
    download(context.routeviews_v6_url, v6_file_gz)
    print(f"Downloaded {v6_file_gz.name}, file hash: {calculate_sha256(v6_file_gz)}")


def extract_routeviews_pfx2as(context):
    v4_file_name = 'routeviews_pfx2asn_ip4.txt'
    v6_file_name = 'routeviews_pfx2asn_ip6.txt'

    extract(v4_file_name, context)
    extract(v6_file_name, context)

    v4_file = Path(context.out_dir_collectors) / v4_file_name
    v6_file = Path(context.out_dir_collectors) / v6_file_name
    out_file = Path(context.out_dir_collectors) / "pfx2asn.txt"

    context.cleanup_out_files += [v4_file, v6_file, out_file]

    with open(v4_file, 'r') as v4, \
            open(v6_file, 'r') as v6, \
            open(out_file, 'w') as out:
        out.write(v4.read())
        out.write(v6.read())
