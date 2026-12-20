-- Pauza i sesja z przycisków kierownicy. Przypisania są w controls.ini w sekcjach RACECOACH_* – podobne sekcje Content Managera
-- (__CM_*) gra czyta jako Ctrl+klawisz. Zakończenie jazdy potwierdza kursant, a grę zamyka agent (session_request.json).
local M = {}

local CONFIRM_AFTER = 0.5  -- s: podwójne kliknięcie nie może od razu zakończyć jazdy
local MENU_TIMEOUT = 15    -- s: pytanie bez pauzy (menu gry) znika samo
-- Kolory i czcionka jak w panelu.
local BLUE, SLATE, RED = rgbm(0.06, 0.31, 0.96, 1), rgbm(0.106, 0.149, 0.22, 1), rgbm(0.96, 0.16, 0.24, 1)
local WHITE, GREY = rgbm(1, 1, 1, 1), rgbm(0.66, 0.7, 0.75, 1)
local TITLE = 'Bahnschrift:@System;Weight=Bold;Style=Italic;Stretch=Condensed'

local base, ride
local asked, paused, sent = nil, false, nil

-- Przyciski powstają chwilę po starcie, gdy gra ma już wczytane sterowanie.
local actions, buttons, ready = {}, nil, 0

local function connect()
  buttons = {}
  for id, action in pairs(actions) do
    local b = ac.ControlButton(id)
    b:setAlwaysActive(true)
    b:onPressed(function () if not M.blocked() then action() end end)
    buttons[id] = b
  end
end

local function say(title, text) ac.setMessage(title, text or '', nil, 4) end

local function close(resume)
  if resume and paused then ac.tryToPause(false) end
  asked, paused = nil, false
end

local function finish()
  if io.save(base .. 'session_request.json', JSON.stringify({ action = 'finish', at = os.time() })) then
    sent = os.clock()
  else
    close(true)
    say('Nie udało się zakończyć jazdy', 'Zakończ ją na ekranie stanowiska')
  end
end

actions.RACECOACH_PAUSE = function ()
  if asked then close(true) return end
  if ride and ride.group then say('W sesji grupowej nie ma pauzy') return end
  ac.tryToPause(not ac.getSim().isPaused)
end

actions.RACECOACH_START = function ()
  if not asked and ac.getSim().isInMainMenu then ac.tryToStart() end
end

actions.RACECOACH_PITS = function ()
  if asked or ac.getSim().isInMainMenu then return end
  if ride and ride.waiting then say('Czekamy na sygnał startu') return end
  if ac.getSim().isPaused then ac.tryToPause(false) end
  ac.tryToTeleportToPits()
end

actions.RACECOACH_RESTART = function ()
  if asked then return end
  if ride and ride.group then say('Sesję grupową zaczyna od nowa instruktor') return end
  if ride and ride.race then say('Wyścigu nie można zacząć od nowa', 'Zakończ jazdę i uruchom ją jeszcze raz') return end
  if ac.getSim().isPaused then ac.tryToPause(false) end
  ac.tryToRestartSession()
end

actions.RACECOACH_FINISH = function ()
  if sent then return end
  if asked then
    if os.clock() - asked > CONFIRM_AFTER then finish() end
    return
  end
  if not ride then return end
  if ride.group then say('Sesję grupową kończy instruktor') return end
  local sim = ac.getSim()
  asked = os.clock()
  paused = not sim.isInMainMenu and (sim.isPaused or ac.tryToPause(true))
end

-- Rozmowa z instruktorem: gra podaje tylko stan przycisku, mikrofon włącza agent (intercom.py).
local talk, talking

local function watchTalk()
  if not talk then
    talk = ac.ControlButton('RACECOACH_TALK')
    talk:setAlwaysActive(true)
  end
  local down = ride ~= nil and talk:down()
  if down == talking then return end
  talking = down
  io.save(base .. 'talk.json', JSON.stringify({ on = down, at = os.time() }))
  if down then say('Mówisz do instruktora', 'Puść przycisk, żeby skończyć') end
end

-- folder: pliki wymiany z agentem, blocked: kiedy przyciski mają nie działać (odtwarzanie przejazdu).
function M.init(folder, blocked) base, M.blocked = folder, blocked end

-- Dane z overlay.json: {group, race, waiting} w trakcie jazdy, poza nią nil.
function M.set(data)
  ride = data
  if not data and not sent then close(false) end
end

function M.update()
  if not buttons then
    ready = ready + 1
    if ready > 60 then connect() end
    return
  end
  watchTalk()
  if not asked then return end
  local since = os.clock() - asked
  if sent then
    if os.clock() - sent > 15 then   -- agent nie odpowiada: jazda trwa dalej
      sent = nil
      close(true)
      say('Nie udało się zakończyć jazdy', 'Zakończ ją na ekranie stanowiska')
    end
  elseif paused and since > 1 and not ac.getSim().isPaused then
    close(false)                     -- kursant wrócił do jazdy klawiszem Esc albo z menu gry
  elseif not paused and since > MENU_TIMEOUT then
    close(false)
  end
end

local function choice(x, y, w, h, text, color)
  local from, to = vec2(x, y), vec2(x + w, y + h)
  local hovered = ui.rectHovered(from, to, false)
  ui.drawRectFilled(from, to, hovered and rgbm(color.r + 0.08, color.g + 0.08, math.min(1, color.b + 0.08), 1) or color, 7)
  ui.dwriteDrawTextClipped(text, h * 0.36, from, to, ui.Alignment.Center, ui.Alignment.Center, false, WHITE)
  return hovered and ui.mouseClicked()
end

function M.hud()
  if not asked then return false end
  local size = ui.windowSize()
  local k = math.max(1, size.y / 900)      -- na dużych ekranach większe napisy: czyta się je z fotela
  ui.drawRectFilled(vec2(0, 0), size, rgbm(0, 0, 0, 0.6))
  local w, h = math.min(660 * k, size.x - 40), 260 * k
  local x, y = (size.x - w) / 2, (size.y - h) / 2
  local function line(text, font, top, color, face)
    if face then ui.pushDWriteFont(face) end
    ui.dwriteDrawTextClipped(text, font * k, vec2(x + 16, y + top * k), vec2(x + w - 16, y + (top + font * 1.6) * k),
      ui.Alignment.Center, ui.Alignment.Center, false, color)
    if face then ui.popDWriteFont() end
  end
  ui.drawRectFilled(vec2(x, y), vec2(x + w, y + h), rgbm(0.031, 0.047, 0.071, 0.97), 12)
  ui.drawRect(vec2(x, y), vec2(x + w, y + h), rgbm(0.14, 0.19, 0.26, 1), 12)
  for i = 0, 1 do   -- dwa czerwone ukośniki ze znaku RaceCoach
    local left, top = size.x / 2 + (i * 12 - 11) * k, y + 18 * k
    ui.pathLineTo(vec2(left + 4 * k, top))
    ui.pathLineTo(vec2(left + 11 * k, top))
    ui.pathLineTo(vec2(left + 7 * k, top + 14 * k))
    ui.pathLineTo(vec2(left, top + 14 * k))
    ui.pathFillConvex(RED)
  end
  if sent then
    line('Kończymy jazdę', 38, 70, WHITE, TITLE)
    line('Zapisujemy przejazd, gra zaraz się zamknie.', 18, 138, GREY)
    return true
  end
  line('Zakończyć jazdę?', 38, 32, WHITE, TITLE)
  line('Przejechane okrążenia są zapisane.', 17, 92, GREY)
  local back = buttons.RACECOACH_PAUSE:configured() and 'przycisk pauzy' or 'Esc'
  line('Jeszcze raz ten sam przycisk kończy, ' .. back .. ' wraca do jazdy.', 17, 121, GREY)
  local half, top = (w - 60 * k) / 2, y + h - 80 * k
  if choice(x + 20 * k, top, half, 56 * k, 'Zakończ', BLUE) then finish() end
  if choice(x + 40 * k + half, top, half, 56 * k, 'Wróć do jazdy', SLATE) then close(true) end
  if not paused and ui.keyboardButtonPressed(ui.KeyIndex.Escape, false) then close(false) end
  return true
end

M.status = function ()
  return 'Przyciski sesji: ' .. (buttons and buttons.RACECOACH_FINISH:configured() and 'zakończenie jazdy ustawione' or 'zakończenie jazdy bez przycisku')
end

return M
