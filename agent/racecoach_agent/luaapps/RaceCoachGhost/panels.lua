-- Okienka tekstowe rysowane przez grę: Wyścig, Wskazówki, Instruktor oraz napisy na środku ekranu (start, kliknij grę).
-- Teksty przychodzą gotowe od agenta (overlay/ingame.py). Układ wierszy liczymy tylko po zmianie tekstu albo rozmiaru ekranu.
local M = { fonts = {} }       -- fonts i spaced ustawia hud.lua

local WHITE, MUTED, WARN = rgbm(1, 1, 1, 1), rgbm.new('#a9b2bf'), rgbm.new('#ffc24d')
local SOFT, GREEN, BLUE = rgbm.new('#c9d2de'), rgbm.new('#3dd68c'), rgbm.new('#3f74ff')
local BOLD = 'Segoe UI:@System;Weight=Bold'
local BIG = 'Bahnschrift:@System;Weight=Bold;Style=Italic;Stretch=Condensed'
local START, CENTER, END = ui.Alignment.Start, ui.Alignment.Center, ui.Alignment.End
local FRESH_S = 8              -- tyle świeci ramka nowej wiadomości i nowych wskazówek

local data = { message = { goal = '', targets = {}, text = '', id = '', dim = true } }
local fresh, seen = {}, {}
local built, builtFor = nil, nil

local function letters(text) return text:gmatch('[%z\1-\127\194-\244][\128-\191]*') end

local function width(text, face, font, k)
  ui.pushDWriteFont(face)
  local size = ui.measureDWriteText(text, font * k).x / k
  ui.popDWriteFont()
  return size
end

-- Podział na wiersze; słowo dłuższe niż wiersz (np. adres) dzielimy po literach.
local function wrap(text, face, font, limit, k)
  local rows, row = {}, ''
  limit = limit * 1.02         -- gra mierzy tekst odrobinę szerzej niż przeglądarka
  for word in text:gmatch('%S+') do
    local longer = row == '' and word or row .. ' ' .. word
    if width(longer, face, font, k) <= limit then
      row = longer
    else
      if row ~= '' then rows[#rows + 1] = row end
      row = word
      if width(word, face, font, k) > limit then
        row = ''
        for letter in letters(word) do
          if row ~= '' and width(row .. letter, face, font, k) > limit then rows[#rows + 1], row = row, '' end
          row = row .. letter
        end
      end
    end
  end
  if row ~= '' then rows[#rows + 1] = row end
  return rows
end

local function shorten(text, face, font, limit, k)
  if width(text, face, font, k) <= limit then return text end
  local out = ''
  for letter in letters(text) do
    if width(out .. letter .. '…', face, font, k) > limit then break end
    out = out .. letter
  end
  return out .. '…'
end

-- Okienko to lista gotowych napisów i kółek; draw tylko je powtarza.
local function panel(id, x, y, w, title, alpha)
  local p = { id = id, x = x, y = y, w = w, h = 0, alpha = alpha }
  local items = {}
  local function tint(color) return alpha and rgbm(color.r, color.g, color.b, color.mult * alpha) or color end
  function p.text(value, face, font, left, top, wide, color, align)
    if value ~= '' then items[#items + 1] = { value, face, font, left, top, wide, tint(color), align } end
  end
  function p.badge(left, top) items[#items + 1] = { left, top } end
  function p.draw(at, text, k)
    for _, i in ipairs(items) do
      if #i == 2 then
        ui.drawCircleFilled(at(i[1], i[2]), 13 * k, BLUE, 28)
      else
        text(i[1], i[2], i[3], i[4], i[5], i[6], i[7], i[8])
      end
    end
    if fresh[id] and os.clock() < fresh[id] then ui.drawRect(at(-1, -1), at(p.w + 1, p.h + 1), BLUE, 11 * k, ui.CornerFlags.All, 2 * k) end
  end
  p.text(M.spaced(title), M.fonts.title, 11, 34, 12, w - 48, id == 'w-msg' and WHITE or MUTED)
  return p
end

local function race(r, k)
  local p = panel('w-race', 0.02, 0.24, 278, r.title)
  p.text(M.spaced(r.left), M.fonts.title, 11, 110, 12, 155, MUTED, END)
  p.text(r.place, M.fonts.digits, 40, 14, 23, 120, WHITE)
  ui.pushDWriteFont(M.fonts.digits)
  local after = ui.measureDWriteText('0', 40 * k).x / k * #r.place
  ui.popDWriteFont()
  p.text(r.of, M.fonts.text, 14, 14 + math.min(after, 100) + 8, 50, 100, MUTED)
  local y = 78
  for _, row in ipairs({ { 'Przed', r.ahead }, { 'Za', r.behind } }) do
    local car = row[2]
    if car then
      local gap = width(car.gap, M.fonts.digits, 14, k) + 4
      p.text(row[1], M.fonts.text, 12, 14, y + 2, 44, MUTED)
      p.text(shorten(car.name, M.fonts.text, 14, 196 - gap, k), M.fonts.text, 14, 60, y, 204 - gap, WHITE)
      p.text(car.gap, M.fonts.digits, 14, 164, y + 1.5, 100, WHITE, END)
      y = y + 25
    end
  end
  for _, line in ipairs(wrap(r.note, M.fonts.text, 13, 250, k)) do
    p.text(line, M.fonts.text, 13, 14, y + 2, 254, WARN)
    y = y + 17
  end
  p.h = y + (r.note ~= '' and 14 or 7)
  return p
end

local function tips(t, k)
  local p = panel('w-tips', 0.02, 0.66, 368, 'WSKAZÓWKI')
  local y = 33
  if not t then
    p.text('Pojawią się po okrążeniu.', M.fonts.text, 14, 14, y, 340, MUTED)
    p.h = 65
    return p
  end
  p.text(M.spaced(t.title), M.fonts.title, 11, 130, 12, 225, MUTED, END)
  for _, line in ipairs(wrap(t.summary, M.fonts.text, 13, 340, k)) do
    p.text(line, M.fonts.text, 13, 14, y + 0.5, 346, SOFT)
    y = y + 18.2
  end
  for _, tip in ipairs(t.lines) do
    y = y + 8
    p.badge(27, y + 13)
    p.text(tip.corner, BOLD, 13, 14, y + 4.4, 26, WHITE, CENTER)
    local rows = wrap(tip.text, M.fonts.text, 14, 304, k)
    for i, line in ipairs(rows) do p.text(line, M.fonts.text, 14, 50, y + 0.5 + (i - 1) * 19.6, 310, WHITE) end
    y = y + math.max(26, #rows * 19.6)
  end
  p.h = y + 12
  return p
end

local function message(m, pit, k)
  local p = panel('w-msg', 0.73, 0.03, 348, 'INSTRUKTOR', m.dim and pit == '' and 0.55 or nil)
  local y = 33
  if pit ~= '' then
    for _, line in ipairs(wrap(pit, BOLD, 24, 320, k)) do
      p.text(line, BOLD, 24, 14, y, 330, WARN)
      y = y + 32
    end
    y = y + 6
  end
  for _, line in ipairs(wrap(m.goal, M.fonts.text, 13, 320, k)) do
    p.text(line, M.fonts.text, 13, 14, y, 326, SOFT)
    y = y + 17
  end
  if #m.targets > 0 then y = y + 5 end
  for _, target in ipairs(m.targets) do
    local value = width(target.value, BOLD, 13, k)
    if target.done then p.text('✓', BOLD, 13, 14, y, 16, GREEN) end
    p.text(target.value, BOLD, 13, 334 - value - 6, y, value + 6, WHITE, END)
    for _, line in ipairs(wrap(target.text, M.fonts.text, 13, 294 - value, k)) do
      p.text(line, M.fonts.text, 13, 33, y, 300 - value, target.done and GREEN or SOFT)
      y = y + 17
    end
  end
  if m.text ~= '' then
    y = y + 4
    for _, line in ipairs(wrap(m.text, M.fonts.text, 17, 320, k)) do
      p.text(line, M.fonts.text, 17, 14, y + 0.5, 328, WHITE)
      y = y + 23.8
    end
  end
  p.h = y + 12
  return p
end

function M.set(new, now)
  data, built = new, nil
  for id, part in pairs({ ['w-msg'] = new.message, ['w-tips'] = new.tips or {} }) do
    if part.id and part.id ~= '' and part.id ~= seen[id] then fresh[id] = now + FRESH_S end
    seen[id] = part.id
  end
end

function M.list(k, pit)
  local key = k .. pit
  if not built or builtFor ~= key then
    built, builtFor = { tips(data.tips, k), message(data.message, pit, k) }, key
    if data.race then built[3] = race(data.race, k) end
  end
  return built
end

local function centered(text, face, font, size, y, color, box, padX, padY)
  ui.pushDWriteFont(face)
  local m = ui.measureDWriteText(text, font)
  local x, top = size.x / 2, y - m.y / 2
  if box then ui.drawRectFilled(vec2(x - m.x / 2 - padX, top - padY), vec2(x + m.x / 2 + padX, top + m.y + padY), box, padY) end
  local from, to = vec2(x - m.x / 2 - font, top), vec2(x + m.x / 2 + font, top + m.y * 1.2)
  if not box then
    local shift = vec2(0, font * 0.03)
    ui.dwriteDrawTextClipped(text, font, from + shift, to + shift, CENTER, START, false, rgbm(0, 0, 0, 0.7))
  end
  ui.dwriteDrawTextClipped(text, font, from, to, CENTER, START, false, color)
  ui.popDWriteFont()
end

function M.center(size, k, focusLost)
  local big = data.big
  if big and big.kind == 'wait' then
    centered(big.text, BIG, 30 * k, size, size.y * 0.28, WHITE, rgbm(8 / 255, 12 / 255, 18 / 255, 0.8), 22 * k, 10 * k)
  elseif big then
    centered(big.text, BIG, (big.kind == 'go' and 110 or 140) * k, size, size.y * 0.28, big.kind == 'go' and GREEN or WARN)
  end
  if focusLost then centered('Kliknij obraz gry, żeby przejąć sterowanie', BOLD, 20 * k, size, size.y * 0.2, WHITE, BLUE, 26 * k, 14 * k) end
end

return M
