-- Nakładki rysowane przez grę: Delta i Czasy tutaj, mapa w minimap.lua, a teksty w panels.lua. Są częścią jej klatki,
-- więc nie migają jak przezroczyste okno nad grą: tło jest rysowane zawsze, a zmieniają się tylko wartości. Podaje je agent (overlay/ingame.py) przez pamięć współdzieloną.
-- Wymiary, kolory i położenie jak na stronie nakładek (overlay.css, overlay.js).
local M = {}
local minimap = require('minimap')
local panels = require('panels')

-- Układ pamięci musi zgadzać się z FORMAT i TEXTS w ingame.py.
local ok, channel = pcall(ac.writeMemoryMappedFile, 'AcTools.CSP.Limited.RaceCoachHud2', [[
  int version; int heartbeat; int drawn; int active; int showTime; int showDelta; float deltaMs; int lastMs; int lastValid;
  int bestMs; int pbMs; int voidMs; int textId; int boardId; int focusLost;
  char lap[48]; char stage[24]; char versus[64]; char reason[96]; char pit[96]; char board[16384];
]])
if not ok then
  ac.log('RaceCoach: brak kanału nakładek: ' .. tostring(channel))
  channel = nil
end

local WHITE, MUTED, WARN = rgbm(1, 1, 1, 1), rgbm.new('#a9b2bf'), rgbm.new('#ffc24d')
local GREEN, RED, BEST = rgbm.new('#3dd68c'), rgbm.new('#ff6b78'), rgbm.new('#c9a2ff')
local PANEL, LINE, MID, BRAND = rgbm(8 / 255, 12 / 255, 18 / 255, 0.86), rgbm.new('#243043'), rgbm.new('#c9d2de'), rgbm.new('#f5283c')
local TEXT, TITLE = 'Segoe UI:@System', 'Segoe UI:@System;Weight=SemiBold'
local DIGITS = 'Bahnschrift:@System;Weight=Medium;Stretch=SemiCondensed'
local DIGITS_BOLD = 'Bahnschrift:@System;Weight=Bold;Stretch=SemiCondensed'
panels.fonts = { text = TEXT, title = TITLE, digits = DIGITS_BOLD }
local START, CENTER, END = ui.Alignment.Start, ui.Alignment.Center, ui.Alignment.End

local layout = {}
local beat, beatAt = nil, -10
local textId, texts = nil, { lap = '', stage = '', versus = '', reason = '', pit = '' }
local boardId
local shown, shownText, stepAt, textAt = nil, '—', 0, 0

local function read(chars, size)
  local out = {}
  for i = 0, size - 1 do
    local byte = chars[i]
    if byte == 0 then break end
    out[#out + 1] = string.char(byte % 256)
  end
  return table.concat(out)
end

-- Nagłówki mają rozstrzelone litery (letter-spacing); DWrite tego nie ma, więc wstawiamy najwęższą spację.
panels.spaced = function (text) return (text:gsub('[%z\1-\127\194-\244][\128-\191]*', '%0\226\128\138')) end

local function clock(ms)
  if ms <= 0 then return '—' end
  return string.format('%d:%02d.%03d', math.floor(ms / 60000), math.floor(ms % 60000 / 1000), ms % 1000)
end

local function running(ms)
  ms = math.max(0, ms)
  return string.format('%d:%02d.%d', math.floor(ms / 60000), math.floor(ms % 60000 / 1000), math.floor(ms % 1000 / 100))
end

-- Układ z panelu: {pos = {okno = {x, y}}, off = {okno = true}}; ułamki szerokości i wysokości ekranu.
function M.set(data) layout = data or {} end

local function alive(now)
  if not channel or channel.version < 1 then return false end
  if channel.heartbeat ~= beat then beat, beatAt = channel.heartbeat, now end
  return now - beatAt < 3
end

-- Delta płynnie dochodzi do nowej wartości jak na stronie; cyfry zmieniają się 10 razy na sekundę, żeby dało się je czytać.
local function follow(now)
  if channel.showDelta == 0 then shown, shownText = nil, '—' return end
  if not shown then shown, textAt = channel.deltaMs, 0 end
  if now - stepAt >= 0.05 then stepAt, shown = now, shown + (channel.deltaMs - shown) * 0.25 end
  if now - textAt >= 0.1 then
    textAt = now
    local ms = math.round(shown)
    shownText = string.format('%s%.2f', ms >= 0 and '+' or '−', math.abs(ms) / 1000)
  end
end

-- Każda cyfra ma tę samą szerokość, żeby liczba nie drgała, gdy „1” zmienia się w „2”.
local widths = {}
local function digits(value, font, left, top, width, color, align)
  local known = widths[font] or {}
  widths[font] = known
  local chars, total = {}, 0
  for char in value:gmatch('[%z\1-\127\194-\244][\128-\191]*') do
    local key = (char:match('%d') or char == '−') and '0' or char
    known[key] = known[key] or key == ' ' and font * 0.25 or ui.measureDWriteText(key, font).x      -- sama spacja mierzy się jako zero
    chars[#chars + 1] = { char, total, known[key] }
    total = total + known[key]
  end
  left = left + (align == CENTER and (width - total) / 2 or align == END and width - total or 0)
  for _, c in ipairs(chars) do
    if c[1] == '−' then      -- Bahnschrift nie ma tego znaku, a zastępczy jest za nisko
      ui.drawRectFilled(vec2(left + c[2] + font * 0.04, top + font * 0.67), vec2(left + c[2] + c[3] - font * 0.04, top + font * 0.75), color)
    else
      ui.dwriteDrawTextClipped(c[1], font, vec2(left + c[2] - font, top), vec2(left + c[2] + c[3] + font, top + font * 1.5), CENTER, START, false, color)
    end
  end
end

local function widget(size, k, id, x, y, centered, w, h, draw, alpha)
  if (layout.off or {})[id] then return end
  local pos = (layout.pos or {})[id]
  local left = pos and pos.x * size.x or x * size.x - (centered and w * k / 2 or 0)
  local top = (pos and pos.y or y) * size.y
  left, top = math.max(0, math.min(left, size.x - w * k)), math.max(0, math.min(top, size.y - h * k))
  local function at(px, py) return vec2(left + px * k, top + py * k) end
  local function text(value, face, font, px, py, width, color, align)
    ui.pushDWriteFont(face)
    if face == DIGITS or face == DIGITS_BOLD then
      digits(value, font * k, left + px * k, top + py * k, width * k, color, align)
    else
      ui.dwriteDrawTextClipped(value, font * k, at(px, py), at(px + width, py + font * 1.5), align or START, START, false, color)
    end
    ui.popDWriteFont()
  end
  local function slashes()
    for i = 0, 1 do
      local s = 14 + i * 5.8
      ui.drawQuadFilled(at(s + 1.6, 14.5), at(s + 5.8, 14.5), at(s + 2.6, 24.5), at(s - 1.6, 24.5), BRAND)
    end
  end
  ui.drawRectFilled(at(0, 0), at(w, h), alpha and rgbm(PANEL.r, PANEL.g, PANEL.b, PANEL.mult * alpha) or PANEL, 10 * k)
  if id == 'w-map' then return minimap.draw(at, k, text) end   -- mapa nie ma nagłówka
  slashes()
  draw(at, text, k)
end

local function delta(at, text)
  text(panels.spaced('DELTA'), TITLE, 11, 34, 12, 70, MUTED)
  text(panels.spaced(texts.versus), TITLE, 11, 84, 12, 160, MUTED, END)
  local color = not shown and WHITE or shownText:sub(1, 1) == '+' and RED or GREEN
  text(shownText, DIGITS_BOLD, 40, 14, 24, 230, color, CENTER)
  ui.drawRectFilled(at(14, 85), at(244, 95), LINE, 5 * (at(1, 0).x - at(0, 0).x))
  if shown then
    local part = math.min(math.abs(shown) / 1000, 1) * 115
    ui.drawRectFilled(at(shown < 0 and 129 - part or 129, 85), at(shown < 0 and 129 or 129 + part, 95), color)
  end
  ui.drawRectFilled(at(129, 85), at(131, 95), MID)
end

local function times(at, text)
  text(panels.spaced(texts.lap), TITLE, 11, 34, 12, 160, MUTED)
  text(panels.spaced(texts.stage), TITLE, 11, 184, 12, 80, MUTED, END)
  text(channel.showTime == 1 and running(ac.getCar(0).lapTimeMs) or '—', DIGITS_BOLD, 32, 14, 28.6, 250, WHITE)
  local cells = { { 'Ostatnie', channel.lastMs, channel.lastValid == 0 and RED or WHITE }, { 'Najlepsze', channel.bestMs, BEST },
    { 'Rekord', channel.pbMs, WHITE } }
  for i, cell in ipairs(cells) do
    local x = 14 + (i - 1) * 85.3
    text(cell[1], TEXT, 11, x, 77, 80, MUTED)
    text(clock(cell[2]), DIGITS, 15, x, 91.5, 84, cell[3])
  end
  if channel.voidMs > 0 then
    ui.drawRectFilled(at(14, 118), at(264, 119), LINE)
    text('Szybciej, ale niezaliczone', TEXT, 12, 14, 125, 180, WARN)
    text(clock(channel.voidMs), DIGITS_BOLD, 12, 184, 124, 80, WARN, END)
    text(texts.reason, TEXT, 10, 14, 141, 250, MUTED)
  end
end

-- replaying: powtórka z menu gry; okienek wtedy nie ma, ale okno nad grą też nie ma się pokazać.
function M.draw(replaying)
  local now = os.clock()
  if not alive(now) then return end
  -- Licznik dla agenta: okno nad grą chowa te okienka, dopóki rysuje je gra.
  channel.drawn = (channel.drawn + 1) % 2000000000
  if channel.active == 0 then return end
  if channel.textId ~= textId then
    textId = channel.textId
    texts = { lap = read(channel.lap, 48), stage = read(channel.stage, 24), versus = read(channel.versus, 64), reason = read(channel.reason, 96), pit = read(channel.pit, 96) }
  end
  if channel.boardId ~= boardId then
    boardId = channel.boardId
    local parsed, data = pcall(JSON.parse, read(channel.board, 16384))
    if parsed and data then panels.set(data, now) end
  end
  if replaying then return end
  follow(now)
  local size = ui.windowSize()
  local k = math.max(0.6, math.min(size.y / 900, 2.4))
  widget(size, k, 'w-delta', 0.5, 0.12, true, 258, 107, delta)
  widget(size, k, 'w-times', 0.02, 0.03, false, 278, channel.voidMs > 0 and 167 or 122, times)
  widget(size, k, 'w-map', 0.8, 0.62, false, 256, 256)
  for _, p in ipairs(panels.list(k, texts.pit)) do
    widget(size, k, p.id, p.x, p.y, false, p.w, p.h, p.draw, p.alpha)
  end
  panels.center(size, k, channel.focusLost == 1)
end

return M
