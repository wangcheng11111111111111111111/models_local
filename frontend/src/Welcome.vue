<template>
<svg class="scene" viewBox="0 0 400 150" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
  <defs>
    <pattern id="shade" width="4" height="4" patternUnits="userSpaceOnUse"><path d="M0 4 4 0" opacity=".45"/></pattern>
    <g id="pine" fill="currentColor"><path d="M0 0 -4 14 -2 13 -7 24 -3 22 -9 34 0 32 8 34 4 24 7 25 3 15 5 16Z"/><path d="M0 29v12" stroke-width="2"/></g>
    <path id="star" d="M0 -8 Q1 -1 7 0 Q1 1 0 8 Q-1 1 -7 0 Q-1 -1 0 -8Z"/>
  </defs>
  <circle cx="274" cy="71" r="40" fill="#ff805d" stroke="none"/>
  <g stroke-width="1.4">
    <path d="M22 113 65 93 80 94 114 74 129 82 151 77 226 99 264 80 277 84 310 66 318 73 324 72 376 111" fill="var(--bg)"/>
    <path d="M279 86 310 66 303 78 307 77 287 98 274 99Z M72 101 114 74 104 87 109 86 88 105Z" fill="url(#shade)" stroke="none"/>
    <path d="M44 118Q97 87 157 112T291 100Q330 88 384 120" fill="var(--bg)"/>
    <path d="M11 132Q53 112 100 121T218 115Q259 107 288 118T362 124L389 131" fill="var(--bg)"/>
    <path d="M66 55h46m-40-4q4-6 10-4 8-15 16 0 5-1 8 4M302 42h36m-29-4q5-9 12-1l8 1M259 21q6-2 9 4 2-6 8-7m4 10q5-1 6 3 2-4 6-4"/>
    <use href="#star" x="125" y="40" fill="#ff805d"/><use href="#star" transform="translate(238 35) scale(.65)" fill="currentColor"/>
    <use href="#pine" transform="translate(62 91) scale(.66)"/><use href="#pine" transform="translate(83 71) scale(1.25)"/><use href="#pine" transform="translate(98 94) scale(.7)"/>
    <use href="#pine" transform="translate(324 87) scale(.94)"/><use href="#pine" transform="translate(340 78) scale(1.15)"/><use href="#pine" transform="translate(357 101) scale(.57)"/>
    <path d="M36 134h85m-33 5h28m6-4h160m8 0h67m-81 5h23M108 126l-3-5m6 5 2-6m186 7 2-5m3 6 5-5"/>
  </g>
  <g stroke="#252522" stroke-width="3" fill="#fffdf7">
    <path d="M163 132q-3-36 16-46h33q17 11 18 46Z"/>
    <path d="M172 93q-19 8-30 1l7 9-12 4q22 5 38-8Z" fill="#fa7149"/>
    <path d="M173 89q-9 3-2 12 19 5 42-2l-2-10Z" fill="#fa7149"/>
    <g transform="rotate(-7 190 65)">
      <path d="M190 36V19"/><circle cx="190" cy="15" r="6" fill="#ff805d"/>
      <rect x="148" y="54" width="87" height="26" rx="8" fill="#ff805d"/>
      <rect x="155" y="33" width="74" height="61" rx="25"/>
      <rect x="169" y="49" width="56" height="34" rx="16" fill="#252522"/>
      <path d="M186 62v7m25-7v7" stroke="white" stroke-width="5"/>
      <path d="M194 70q4 5 8 0" stroke="white" stroke-width="1.8"/>
      <path d="M161 58v9" stroke-width="2"/>
    </g>
    <path d="M171 109q-13 30 21 23 8-13-12-13l2-5"/>
    <path d="M186 127h77v6h-77Z" fill="#dddcd7"/>
    <path d="M201 127l11-37q1-4 6-4h58q5 0 3 5l-11 38q-1 4-6 4h-59Z" fill="#f6f4ee"/>
    <use href="#star" x="240" y="110" fill="#fa7149" stroke-width="1.6"/>
    <path d="M124 116q-12-3-7 6l8 2M122 112h24l-3 21h-18Z" fill="#ff805d" stroke-width="2"/>
    <path d="M131 106c-8-7 7-8 1-15m6 15q-3-3 1-8" fill="none" stroke-width="1.6"/>
  </g>
</svg>
</template>
