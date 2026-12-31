import os
import csv
import json
import random
from html import escape

import feedparser
import requests
from google import genai
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

TOPICS_FILE = "topics.txt"        # one article idea per line
DONE_FILE = "posted_topics.txt"
OUTPUT_CSV = "new_posts.csv"
TREND_FEED = "https://www.boredpanda.com/feed/"  # headlines only, as a sign of what is popular


def read_lines(path):
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [line.strip() for line in f if line.strip()]


def ask_gemini(prompt):
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt,
        config={"response_mime_type": "application/json"},
    )
    return json.loads(response.text)


def find_trend_topic(done):
    feed = feedparser.parse(TREND_FEED, agent="Mozilla/5.0")
    headlines = [entry.title for entry in feed.entries[:30]]
    if not headlines:
        raise RuntimeError("Could not read the trend feed.")
    recent = sorted(done) if len(done) < 300 else list(done)[-300:]
    return ask_gemini(f"""These headlines show what readers enjoy right now:
{json.dumps(headlines)}
Suggest ONE new, evergreen article topic in a popular theme from them.
Do not reuse or reword any headline. No real people, news, tragedies or adult themes.
It must be easy to illustrate with stock photos.
It must differ clearly from these past topics: {json.dumps(recent)}
Return JSON: {{"topic": "..."}}""")["topic"].strip()


def write_article(topic):
    count = random.randint(8, 14)
    return ask_gemini(f"""You are a senior magazine editor. Write an original, detailed article about: {topic}
Do not invent quotes, statistics or news events.
Return JSON with these keys:
"title": headline under 80 characters (if it mentions a number of items, use {count})
"intro": 80-120 words
"hero_query": 2-4 word stock photo search for the cover image
"sections": exactly {count} items, each with "heading", "text" (120-180 words) and
  "image_query" (2-4 concrete words describing a photo that shows that section)
"conclusion": 60-90 words
Plain text only, no HTML or markdown.""")


def unsplash_get(url, **params):
    resp = requests.get(
        url,
        headers={"Authorization": "Client-ID " + os.environ["UNSPLASH_ACCESS_KEY"]},
        params=params,
        timeout=20,
    )
    resp.raise_for_status()
    return resp.json()


def find_photo(query, used):
    data = unsplash_get("https://api.unsplash.com/search/photos",
                        query=query, orientation="landscape", per_page=10)
    for photo in data.get("results", []):
        if photo["id"] not in used:
            used.add(photo["id"])
            # Unsplash requires this call whenever a photo is used
            unsplash_get(photo["links"]["download_location"])
            return photo
    return None


def figure(photo, alt):
    ref = "?utm_source=auto_blogger&utm_medium=referral"
    return (
        '<figure style="margin:0 0 20px;">'
        f'<img src="{escape(photo["urls"]["regular"])}" alt="{escape(alt)}" '
        'style="width:100%;height:auto;aspect-ratio:3/2;object-fit:cover;border-radius:10px;"/>'
        '<figcaption style="font-size:12px;opacity:.6;margin-top:6px;">'
        f'Photo: <a href="{escape(photo["user"]["links"]["html"] + ref)}">{escape(photo["user"]["name"])}</a>'
        f' on <a href="https://unsplash.com/{ref}">Unsplash</a>'
        '</figcaption></figure>'
    )


def build_html(article):
    used = set()
    hero = find_photo(article["hero_query"], used)
    if not hero:
        raise RuntimeError("No cover photo found, not publishing.")

    # The cover goes first so Blogger can use it as the thumbnail
    out = ['<div style="max-width:720px;margin:0 auto;font-size:18px;line-height:1.75;">',
           figure(hero, article["title"]),
           f'<p style="font-size:21px;line-height:1.6;">{escape(article["intro"])}</p>',
           "<!--more-->"]

    for number, section in enumerate(article["sections"], 1):
        out.append(
            '<h2 style="font-size:26px;line-height:1.3;margin:44px 0 16px;">'
            f'{number}. {escape(section["heading"])}</h2>'
        )
        photo = find_photo(section["image_query"], used)
        if photo:
            out.append(figure(photo, section["heading"]))
        out.append(f'<p>{escape(section["text"])}</p>')

    out.append('<hr style="margin:44px 0 24px;opacity:.3;"/>')
    out.append(f'<p>{escape(article["conclusion"])}</p></div>')
    return "\n".join(out), hero["urls"]["regular"]


def main():
    done = set(read_lines(DONE_FILE))
    topic = next((t for t in read_lines(TOPICS_FILE) if t not in done), None)
    if not topic:
        topic = find_trend_topic(done)
    print(f"Topic: {topic}")

    article = write_article(topic)
    html, cover = build_html(article)

    creds = Credentials.from_authorized_user_info(json.loads(os.environ["BLOGGER_TOKEN_JSON"]))
    service = build("blogger", "v3", credentials=creds)
    post = service.posts().insert(
        blogId=os.environ["BLOGGER_BLOG_ID"],
        body={"title": article["title"], "content": html},
    ).execute()
    print(f"Published: {post['url']}")

    with open(DONE_FILE, "a", encoding="utf-8") as f:
        f.write(topic + "\n")

    new_file = not os.path.exists(OUTPUT_CSV)
    with open(OUTPUT_CSV, "a", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        if new_file:
            writer.writerow(["title", "link", "image_url"])
        writer.writerow([article["title"], post["url"], cover])


if __name__ == "__main__":
    main()
