import os
import csv
import json
import requests
import feedparser
from bs4 import BeautifulSoup
from google import genai
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

# --- CONFIGURATION ---
RSS_URL = "https://www.boredpanda.com/feed/"
POSTED_FILE = "posted_urls.txt"
OUTPUT_CSV = "new_posts.csv"
BLOG_ID = os.environ["BLOGGER_BLOG_ID"]
GEMINI_KEY = os.environ["GEMINI_API_KEY"]

client = genai.Client(api_key=GEMINI_KEY)

def load_posted():
    if not os.path.exists(POSTED_FILE):
        return set()
    with open(POSTED_FILE, "r", encoding="utf-8") as f:
        return set(line.strip() for line in f if line.strip())

def save_posted(url):
    with open(POSTED_FILE, "a", encoding="utf-8") as f:
        f.write(url + "\n")

def save_for_pinterest(title, new_url, image_url):
    file_exists = os.path.exists(OUTPUT_CSV)
    with open(OUTPUT_CSV, "a", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        if not file_exists:
            writer.writerow(["title", "link", "image_url"])
        writer.writerow([title, new_url, image_url])

def get_blogger_service():
    # Loaded from GitHub Secret BLOGGER_TOKEN_JSON
    token_info = json.loads(os.environ["BLOGGER_TOKEN_JSON"])
    creds = Credentials.from_authorized_user_info(token_info)
    return build("blogger", "v3", credentials=creds)

def scrape_article(url):
    headers = {"User-Agent": "Mozilla/5.0"}
    resp = requests.get(url, headers=headers, timeout=20)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")

    paragraphs = [p.get_text(" ", strip=True) for p in soup.select("article p") if len(p.get_text(strip=True)) > 40]
    text_sample = "\n".join(paragraphs[:8])  # Keep it concise for fast rewriting

    images = []
    for img in soup.select("article img"):
        src = img.get("data-src") or img.get("src")
        if src and src.startswith("http") and "avatar" not in src and "logo" not in src:
            if src not in images:
                images.append(src)
    return text_sample, images[:6]  # Grab up to 6 main images

def rewrite_with_gemini(original_title, original_text):
    prompt = f"""
You are a viral entertainment blog editor. Rewrite the following article title and body so it is engaging, completely original, and fun to read.

Original Title: {original_title}
Original Content:
{original_text}

Return strictly valid JSON with two keys:
- "title": A catchy new headline (under 80 characters)
- "body": The rewritten article in clean HTML paragraphs (<p>...</p>), around 200-350 words.
"""
    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt,
        config={"response_mime_type": "application/json"},
    )
    return json.loads(response.text)

def main():
    posted = load_posted()
    feed = feedparser.parse(RSS_URL)

    target_entry = None
    for entry in feed.entries:
        if entry.link not in posted:
            target_entry = entry
            break

    if not target_entry:
        print("No new articles to post.")
        return

    print(f"Processing: {target_entry.title}")
    raw_text, images = scrape_article(target_entry.link)
    if not images:
        print("No images found, skipping.")
        save_posted(target_entry.link)
        return

    rewritten = rewrite_with_gemini(target_entry.title, raw_text)
    new_title = rewritten["title"]
    html_body = rewritten["body"]

    # Append images nicely below the intro
    for img_url in images:
        html_body += f'\n<p><img src="{img_url}" style="max-width:100%; height:auto; border-radius:6px;" /></p>'

    service = get_blogger_service()
    post_body = {
        "kind": "blogger#post",
        "blog": {"id": BLOG_ID},
        "title": new_title,
        "content": html_body,
    }
    created_post = service.posts().insert(blogId=BLOG_ID, body=post_body).execute()
    new_url = created_post.get("url")
    print(f"Published: {new_url}")

    save_posted(target_entry.link)
    save_for_pinterest(new_title, new_url, images[0])

if __name__ == "__main__":
    main()
