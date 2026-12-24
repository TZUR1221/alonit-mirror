#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
עלונית — מראת העלונים
══════════════════════

**למה זה קיים:** חלק ממאגרי העלונים מגישים את ה-PDF דרך הפניה לאחסון
חתום, וזה בדיוק מה שסינון נטפרי חוסם. אומת 24/12/2026: הורדה מ-
‎shimonyosef.co.il מחזירה 418 עם דף חסימה, בעוד ה-API עצמו מחזיר 200.

הרנר של GitHub אינו מאחורי סינון. לכן הוא מוריד את הקבצים פעם אחת
בשבוע ומפרסם אותם כ-Release, ו**הורדת נכס מ-GitHub Releases עוברת
סינון** (אומת: 45MB ירדו בפועל).

⚠️ **הסקריפט הזה אינו משנה את העלונים ואינו טוען לבעלות עליהם.** הוא
   מעתיק קבצים שפורסמו לציבור, כפי שהם, כדי שיגיעו למי שהרשת שלו
   חוסמת את המקור.

שימוש:
    python mirror.py --out out --week 2026-12-26
"""

import argparse
import datetime
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

# ───────────────────────────── הגדרות ─────────────────────────────

# כמה עלונים למשוך מכל מקור. ⚠️ אלה אינם כל העלונים הקיימים: שמעון
# יוסף לבדו מפרסם 1,905 עלונים, ומשיכת כולם הייתה כ-2.5GB בשבוע.
# הגבול הוא לפי פופולריות, ששם נמצא כמעט כל הביקוש האמיתי.
TOP_SHIMONYOSEF = 120
TOP_DIRSHU = 60

MAX_FILE_BYTES = 40 * 1024 * 1024      # תקרה לעלון בודד (אוגדן = 23MB)
MAX_TOTAL_BYTES = 400 * 1024 * 1024    # תקרה לשבוע שלם
TIMEOUT = 90

# ⚠️ דרשו יושב מאחורי Cloudflare, שחוסמת ב-403 בקשה שאינה נראית כמו
#    דפדפן. אותן כותרות בדיוק שבתוכנה עצמה.
HEADERS = {
    'User-Agent': ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                   '(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'),
    'Accept': '*/*',
    'Accept-Language': 'he-IL,he;q=0.9,en-US;q=0.8,en;q=0.7',
    'sec-ch-ua': '"Chromium";v="131", "Not_A Brand";v="24"',
    'sec-ch-ua-mobile': '?0',
    'sec-ch-ua-platform': '"Windows"',
    'Sec-Fetch-Dest': 'empty',
    'Sec-Fetch-Mode': 'cors',
    'Sec-Fetch-Site': 'same-origin',
}


def log(message):
    print(message, flush=True)


# ───────────────────────────── רשת ─────────────────────────────

def encode_url(url):
    """
    ⚠️ כתובות העלונים בדרשו מכילות עברית, ו-urllib זורק
    'ascii codec can't encode' על כתובת כזו. חייבים לקודד את הנתיב.
    """
    parts = urllib.parse.urlsplit(url)
    return urllib.parse.urlunsplit((
        parts.scheme,
        parts.netloc.encode('idna').decode('ascii') if any(ord(c) > 127 for c in parts.netloc)
        else parts.netloc,
        urllib.parse.quote(parts.path, safe="/%:@!$&'()*+,;=~-._"),
        urllib.parse.quote(parts.query, safe="/?=&%"),
        '',
    ))


def fetch(url, retries=3):
    """מוריד בתים. מחזיר None במקום לזרוק — אתר שנפל אינו מבטל את השבוע."""
    last = None
    safe = encode_url(url)
    for attempt in range(retries):
        try:
            request = urllib.request.Request(safe, headers=HEADERS)
            with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
                return response.read()
        except Exception as error:          # noqa: BLE001 — כל תקלה היא דילוג
            last = error
            time.sleep(1.5 * (attempt + 1))
    log('      ✗ %s — %s' % (url[:80], last))
    return None


def fetch_json(url):
    raw = fetch(url)
    if raw is None:
        return None
    try:
        return json.loads(raw.decode('utf-8'))
    except Exception as error:              # noqa: BLE001
        log('      ✗ JSON שבור מ-%s — %s' % (url[:70], error))
        return None


def looks_like_pdf(data):
    """⚠️ חתימת קסם ולא סיומת. דף חסימה מגיע בכתובת שמסתיימת ב-.pdf."""
    return bool(data) and len(data) >= 1024 and data[:5] == b'%PDF-'


def sha256(data):
    return hashlib.sha256(data).hexdigest()


# ───────────────────────────── לוח ─────────────────────────────

def week_key(today=None):
    """
    מזהה השבוע = תאריך השבת הקרובה (או היום, אם היום שבת).
    חייב להיות זהה לחישוב שבתוכנה — אחרת המראה והלקוח לא נפגשים.
    """
    day = today or datetime.date.today()
    # weekday(): שני=0 … שבת=5, ראשון=6
    ahead = (5 - day.weekday()) % 7
    return (day + datetime.timedelta(days=ahead)).isoformat()


# ─────────────────────────── שמעון יוסף ───────────────────────────

SY_BASE = 'https://shimonyosef.co.il'


def shimonyosef_issues(week, limit):
    """
    קריאה אחת מחזירה את כל העלונים עם הגיליון האחרון של כל אחד.
    ‎slot_key נראה כך: "weekly:2026-12-26" — בדיוק מזהה השבוע שלנו.
    """
    log('   מביא את קטלוג שמעון יוסף …')
    data = fetch_json(SY_BASE + '/api/aloni-shabbat/')
    if not data or not data.get('ok'):
        log('   ✗ הקטלוג לא נטען')
        return [], []

    publications = data.get('publications') or []
    log('   %d עלונים בקטלוג' % len(publications))

    catalog = [{
        'sourceId': 'shimonyosef',
        'publicationId': str(p.get('publication_id')),
        'name': (p.get('title') or '').strip(),
        'publisher': (p.get('publisher_name') or '').strip(),
        'language': p.get('language_code') or 'he',
    } for p in publications if p.get('publication_id') and p.get('title')]

    wanted = 'weekly:' + week
    current = [p for p in publications
               if p.get('slot_key') == wanted and p.get('latest_issue_id')]

    # ⚠️ לא כל עלון הוא שבועי. עלון דו-שבועי או חודשי לא יתאים ל-slot_key
    #    של השבוע, ולכן נלקחים גם כאלה שסומנו כנוכחיים.
    if len(current) < limit:
        extra = [p for p in publications
                 if p.get('is_current') and p.get('latest_issue_id')
                 and p.get('slot_key') != wanted]
        current += extra

    def popularity(publication):
        try:
            return int(publication.get('download_count') or 0)
        except (TypeError, ValueError):
            return 0

    current.sort(key=popularity, reverse=True)
    log('   %d גיליונות לשבוע %s' % (len(current), week))

    issues = []
    for publication in current[:limit]:
        issue_id = str(publication.get('latest_issue_id'))
        issues.append({
            'sourceId': 'shimonyosef',
            'publicationId': str(publication.get('publication_id')),
            'title': (publication.get('issue_title')
                      or publication.get('title') or 'עלון').strip(),
            'publication': (publication.get('title') or '').strip(),
            'parasha': (publication.get('parasha') or '').strip() or None,
            'publishedAt': publication.get('issue_date'),
            'url': '%s/api/aloni-shabbat/issues/%s/download' % (SY_BASE, issue_id),
        })
    return issues, catalog


# ───────────────────────────── דרשו ─────────────────────────────

DIRSHU_BASE = 'https://www.dirshu.co.il'
DIRSHU_PARENT = 1841


def dirshu_issues(limit):
    log('   מביא את קטלוג דרשו …')
    publications = []
    for page in range(1, 6):
        url = ('%s/wp-json/wp/v2/categories?parent=%d&per_page=100&page=%d'
               '&_fields=id,name,count&orderby=count&order=desc'
               % (DIRSHU_BASE, DIRSHU_PARENT, page))
        batch = fetch_json(url)
        if not batch:
            break
        publications += [p for p in batch if p.get('count')]
        if len(batch) < 100:
            break

    log('   %d עלונים בקטלוג' % len(publications))
    catalog = [{
        'sourceId': 'dirshu',
        'publicationId': str(p['id']),
        'name': (p.get('name') or '').strip(),
        'publisher': 'דרשו',
        'language': 'he',
    } for p in publications]

    issues = []
    for publication in publications[:limit]:
        url = ('%s/wp-json/wp/v2/posts?categories=%s&per_page=1&orderby=date'
               '&order=desc&_fields=id,title,date,content'
               % (DIRSHU_BASE, publication['id']))
        posts = fetch_json(url)
        if not posts:
            continue
        post = posts[0]
        link = first_pdf_link((post.get('content') or {}).get('rendered') or '')
        if not link:
            continue
        issues.append({
            'sourceId': 'dirshu',
            'publicationId': str(publication['id']),
            'title': clean_title((post.get('title') or {}).get('rendered') or ''),
            'publication': (publication.get('name') or '').strip(),
            'parasha': None,
            'publishedAt': (post.get('date') or '')[:10] or None,
            'url': link,
        })
    log('   %d גיליונות' % len(issues))
    return issues, catalog


PDF_PATTERN = re.compile(r'https?://[^"\'<>\s\\]+\.pdf', re.IGNORECASE)


def first_pdf_link(html):
    """⚠️ הקישור יושב בתוך iframe ועם עוגן #zoom=90, ולא בתוך <a href>."""
    if not html:
        return None
    text = html.replace('\\/', '/')
    match = PDF_PATTERN.search(text)
    if not match:
        return None
    return match.group(0).split('#')[0]


TAG_PATTERN = re.compile(r'<[^>]+>')


def clean_title(raw):
    text = TAG_PATTERN.sub('', raw)
    for entity, char in (('&#8211;', '–'), ('&#8217;', '’'), ('&amp;', '&'),
                         ('&quot;', '"'), ('&#8220;', '"'), ('&#8221;', '"'),
                         ('&nbsp;', ' ')):
        text = text.replace(entity, char)
    text = text.replace('להורדה', '').strip(' -–— ')
    return ' '.join(text.split()) or 'עלון'


# ───────────────────────────── המראה ─────────────────────────────

def mirror(out_dir, week, top_sy=TOP_SHIMONYOSEF, top_dirshu=TOP_DIRSHU):
    os.makedirs(out_dir, exist_ok=True)

    log('── שמעון יוסף ──')
    sy_issues, sy_catalog = shimonyosef_issues(week, top_sy)

    log('')
    log('── דרשו ──')
    dirshu, dirshu_catalog = dirshu_issues(top_dirshu)

    issues = sy_issues + dirshu
    log('')
    log('── הורדה (%d גיליונות) ──' % len(issues))

    seen = set()
    total = 0
    records = []
    blocked = 0

    for issue in issues:
        if total >= MAX_TOTAL_BYTES:
            log('   ⚠️ הגעתי לתקרת השבוע (%dMB). עוצר.' % (MAX_TOTAL_BYTES // 1048576))
            break

        data = fetch(issue['url'])
        if data is None:
            blocked += 1
            continue
        if not looks_like_pdf(data):
            log('      ✗ אינו PDF: %s' % issue['title'][:50])
            blocked += 1
            continue
        if len(data) > MAX_FILE_BYTES:
            log('      ✗ גדול מדי (%dMB): %s'
                % (len(data) // 1048576, issue['title'][:40]))
            continue

        digest = sha256(data)
        if digest in seen:                  # אותו עלון בשני מקורות
            continue
        seen.add(digest)

        name = '%s.pdf' % digest[:16]
        with open(os.path.join(out_dir, name), 'wb') as handle:
            handle.write(data)

        total += len(data)
        records.append({
            'id': digest[:16],
            'file': name,
            'sourceId': issue['sourceId'],
            'publicationId': issue['publicationId'],
            'title': issue['title'],
            'publication': issue['publication'],
            'parasha': issue['parasha'],
            'publishedAt': issue['publishedAt'],
            'sha256': digest,
            'size': len(data),
        })
        log('   ✓ %6dKB  %s' % (len(data) // 1024, issue['title'][:52]))

    index = {
        'week': week,
        'builtAt': datetime.datetime.now(datetime.timezone.utc)
                           .replace(microsecond=0).isoformat(),
        'count': len(records),
        'bytes': total,
        'issues': records,
    }
    write_json(os.path.join(out_dir, 'index.json'), index)
    write_json(os.path.join(out_dir, 'catalog.json'), {
        'builtAt': index['builtAt'],
        'publications': sy_catalog + dirshu_catalog,
    })

    log('')
    log('── סיכום ──')
    log('   נשמרו %d עלונים · %dMB · %d נכשלו'
        % (len(records), total // 1048576, blocked))
    return len(records)


def write_json(path, payload):
    with open(path, 'w', encoding='utf-8') as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=1)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', default='out')
    parser.add_argument('--week', default=None)
    # מגבלות מוקטנות לבדיקה מקומית, בלי לגעת בברירות המחדל של הריצה
    parser.add_argument('--top-shimonyosef', type=int, default=TOP_SHIMONYOSEF)
    parser.add_argument('--top-dirshu', type=int, default=TOP_DIRSHU)
    args = parser.parse_args()

    week = args.week or week_key()
    log('מראת עלונית · שבוע %s' % week)
    log('')

    count = mirror(args.out, week, args.top_shimonyosef, args.top_dirshu)

    # ⚠️ אפס עלונים = כישלון אמיתי, ואסור לפרסם שחרור ריק שידרוס תקין
    return 0 if count > 0 else 1


if __name__ == '__main__':
    sys.exit(main())
