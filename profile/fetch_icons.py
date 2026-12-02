"""One-off helper: fetch simple-icons path data into profile/icons.json."""
import json
import re
import urllib.request
from pathlib import Path

BASE = "https://cdn.jsdelivr.net/npm/simple-icons@13/icons/{slug}.svg"
OUT = Path(__file__).parent / "icons.json"

# tool name -> candidate slugs (first that resolves wins)
TOOLS = {
    "Python": ["python"],
    "C": ["c"],
    "C++": ["cplusplus", "cpp"],
    "Rust": ["rust"],
    "Kotlin": ["kotlin"],
    "JavaScript": ["javascript"],
    "TypeScript": ["typescript"],
    "SQL": ["sql", "postgresql", "mysql"],
    "HTML5": ["html5"],
    "CSS3": ["css3"],
    "Bash": ["gnubash", "bash"],
    "Markdown": ["markdown"],
    "React": ["react"],
    "Vite": ["vite"],
    "Tailwind CSS": ["tailwindcss"],
    "Jetpack Compose": ["jetpackcompose", "android"],
    "Android": ["android"],
    "Next.js": ["nextdotjs"],
    "Three.js": ["threedotjs", "threejs"],
    "Node.js": ["nodedotjs"],
    "Figma": ["figma"],
    "Canva": ["canva", "adobeillustrator"],
    "PWA": ["pwabuilder", "googlechrome"],
    "Framer": ["framer"],
    "FastAPI": ["fastapi"],
    "Flask": ["flask"],
    "MongoDB": ["mongodb"],
    "SQLite": ["sqlite"],
    "PostgreSQL": ["postgresql"],
    "Git": ["git"],
    "GitHub": ["github"],
    "GitHub Actions": ["githubactions"],
    "Docker": ["docker"],
    "Linux": ["linux"],
    "Render": ["render"],
    "OpenAI": ["openai"],
    # links / platforms
    "LinkedIn": ["linkedin"],
    "LeetCode": ["leetcode"],
    "CodeChef": ["codechef"],
    "GeeksforGeeks": ["geeksforgeeks"],
    "HackerRank": ["hackerrank"],
    "X": ["x"],
    "Email": ["maildotru", "protonmail"],
}

# brand colours (hex) for tinting logos
COLOURS = {
    "Python": "#3776AB", "C": "#A8B9CC", "C++": "#00599C", "Rust": "#000000",
    "Kotlin": "#7F52FF", "JavaScript": "#F7DF1E", "TypeScript": "#3178C6",
    "SQL": "#336791", "HTML5": "#E34F26", "CSS3": "#1572B6", "Bash": "#4EAA25",
    "Markdown": "#000000", "React": "#61DAFB", "Vite": "#646CFF",
    "Tailwind CSS": "#06B6D4", "Jetpack Compose": "#4285F4", "Android": "#3DDC84",
    "Next.js": "#000000", "Three.js": "#000000", "Node.js": "#5FA04E",
    "Figma": "#F24E1E", "Canva": "#00C4CC", "PWA": "#4285F4", "Framer": "#0055FF",
    "FastAPI": "#009688", "Flask": "#000000", "MongoDB": "#47A248", "SQLite": "#003B57",
    "PostgreSQL": "#4169E1", "Git": "#F05032", "GitHub": "#181717", "GitHub Actions": "#2088FF",
    "Docker": "#2496ED", "Linux": "#FCC624", "Render": "#46E3B7", "OpenAI": "#412991",
    "LinkedIn": "#0A66C2", "LeetCode": "#FFA116", "CodeChef": "#5B4636", "GeeksforGeeks": "#308732",
    "HackerRank": "#2EC866", "X": "#000000", "Email": "#FF8A3D",
}


def fetch(slug):
    url = BASE.format(slug=slug)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        svg = r.read().decode("utf-8")
    m = re.search(r'<path\s+d="([^"]+)"', svg)
    if not m:
        return None
    return m.group(1)


# hand-drawn glyphs for entries with no matching brand logo
CUSTOM = {
    "Email": ("M3 4.5h18a1.5 1.5 0 011.5 1.5v12a1.5 1.5 0 01-1.5 1.5H3A1.5 1.5 0 011.5 18V6A1.5 1.5 0 013 4.5zm1.2 2.2L12 12.4l7.8-5.7H4.2z", "#FF8A3D", "custom-envelope"),
    "PWA": ("M5 4h6.5v6.5H5zM12.5 4H19v6.5h-6.5zM5 11.5H11.5V18H5zM12.5 11.5H19V18h-6.5z", "#4285F4", "custom-appgrid"),
}


def main():
    icons = {}
    missing = []
    for name, slugs in TOOLS.items():
        d = None
        used = None
        for slug in slugs:
            try:
                d = fetch(slug)
                used = slug
                break
            except Exception:
                continue
        if d:
            icons[name] = {"d": d, "color": COLOURS.get(name, "#FFFFFF"), "slug": used}
        elif name in CUSTOM:
            d, c, s = CUSTOM[name]
            icons[name] = {"d": d, "color": c, "slug": s}
        else:
            missing.append(name)
            icons[name] = {"d": "", "color": COLOURS.get(name, "#FFFFFF"), "slug": None}
    OUT.write_text(json.dumps(icons, indent=1, ensure_ascii=False))
    print(f"wrote {OUT} with {len(icons)} icons")
    if missing:
        print("MISSING:", missing)


if __name__ == "__main__":
    main()
