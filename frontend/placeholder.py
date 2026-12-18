"""포스터가 없는 영화에 대신 보여 주는 이미지 (SVG 문자열, 2:3 비율)."""

POSTER_PLACEHOLDER = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 300">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="#2b3040"/>
      <stop offset="1" stop-color="#14161f"/>
    </linearGradient>
  </defs>
  <rect width="200" height="300" fill="url(#bg)"/>
  <g fill="none" stroke="#8b93a7" stroke-width="5" stroke-linecap="round" stroke-linejoin="round">
    <rect x="62" y="104" width="76" height="62" rx="8"/>
    <path d="M62 124h76M84 104l-8 20M108 104l-8 20M132 104l-8 20"/>
  </g>
  <text x="100" y="206" text-anchor="middle" font-family="sans-serif" font-size="15"
        fill="#8b93a7">포스터 준비 중</text>
</svg>"""
