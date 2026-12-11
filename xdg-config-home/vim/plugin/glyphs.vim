" Reference: https://en.wikipedia.org/wiki/Non-printing_character_in_word_processors
scriptencoding utf-8

let s:glyphs = empty($LC_TERMINAL_GLYPHS) ? 'ascii' : $LC_TERMINAL_GLYPHS

if s:glyphs ==# 'ascii'
  set listchars=tab:>\ ,trail:-,extends:>,precedes:<,nbsp:+
  set fillchars+=vert:\|,fold:-,foldsep:\|,foldopen:-,foldclose:+
  if has('nvim')
    set fillchars+=verthoriz:+,vertleft:+,vertright:+
  endif
else
  set listchars=tab:\ \ →,trail:·,extends:…,precedes:…,nbsp:°
  set fillchars+=diff:─,foldopen:▼,foldclose:›,lastline:…
  if s:glyphs ==# 'nerdfont'
    set fillchars+=foldopen:,foldclose:
  endif
endif
