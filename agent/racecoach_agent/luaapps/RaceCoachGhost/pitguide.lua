-- Droga do boksu: strzałki namalowane na asfalcie (z toru do alei i aleją do stanowiska) i obrys stanowiska.

local M = {}

local color = rgbm(1, 0.45, 0.05, 0.85)
local boxFill = rgbm(1, 0.45, 0.05, 0.25)
local SPACING, BEHIND, AHEAD, APPROACH = 9, 3, 130, 250
local LIFT = 0.035          -- tyle nad asfaltem, żeby strzałka nie migotała z nawierzchnią
local lane, arrows = nil, {}
local down = vec3(0, -1, 0)

local function onGround(x, y, z)
  local hit = physics.raycastTrack(vec3(x, y + 2, z), down, 6)
  return vec3(x, (hit ~= -1 and y + 2 - hit or y) + LIFT, z)
end

function M.set(data)
  lane, arrows = data, {}
  if not data then return end
  -- Punkty strzałek co SPACING metrów, niezależnie od gęstości linii w pliku toru.
  local left = 0
  for i = 1, #data.x - 1 do
    local dx, dz = data.x[i + 1] - data.x[i], data.z[i + 1] - data.z[i]
    local length = math.sqrt(dx * dx + dz * dz)
    while length > 0.01 and left <= length do
      local f = left / length
      arrows[#arrows + 1] = { x = data.x[i] + dx * f, z = data.z[i] + dz * f,
        y = data.y[i] + (data.y[i + 1] - data.y[i]) * f, dx = dx / length, dz = dz / length }
      left = left + SPACING
    end
    left = left - length
  end
end

-- Grot „V” skierowany w stronę jazdy; narożniki osobno rzutowane na tor, więc leży także na pochyłościach.
local function shape(a)
  if a.quads then return a.quads end
  local function at(forward, right)
    return onGround(a.x + a.dx * forward - a.dz * right, a.y, a.z + a.dz * forward + a.dx * right)
  end
  -- Wydłużony wzdłuż jazdy jak znaki na jezdni: z kabiny widać go pod małym kątem.
  local tip, notch = at(2.6, 0), at(0.9, 0)
  local l1, l2, r1, r2 = at(-0.6, -1.15), at(-2.3, -1.15), at(-0.6, 1.15), at(-2.3, 1.15)
  a.quads = { { tip, notch, l2, l1 }, { tip, r1, r2, notch } }
  return a.quads
end

local function nearest(pos)
  local best, bestD = 1, math.huge
  for i, a in ipairs(arrows) do
    local dx, dz = a.x - pos.x, a.z - pos.z
    local d = dx * dx + dz * dz
    if d < bestD then best, bestD = i, d end
  end
  return best, math.sqrt(bestD)
end

local function drawBox(box)
  local s, l = box.side, box.look
  local function at(right, forward)
    local p = box.position + s * right + l * forward
    return onGround(p.x, p.y, p.z)
  end
  local a, b, c, d = at(-1.3, 2.6), at(1.3, 2.6), at(1.3, -2.6), at(-1.3, -2.6)
  render.quad(a, b, c, d, boxFill)
  local w = 0.18
  render.quad(a, b, at(1.3, 2.6 - w), at(-1.3, 2.6 - w), color)
  render.quad(d, c, at(1.3, w - 2.6), at(-1.3, w - 2.6), color)
  render.quad(a, at(w - 1.3, 2.6), at(w - 1.3, -2.6), d, color)
  render.quad(b, at(1.3 - w, 2.6), at(1.3 - w, -2.6), c, color)
end

-- status: called (wezwany), pitlane (w alei), service/stopped (w boksie, potem wyjazd)
function M.draw(car, status)
  if not lane or #arrows == 0 then return end
  local pos = car.position
  local first, distance = nearest(pos)
  if distance > (first == 1 and APPROACH or 40) then return end
  local ok, box = pcall(function () return car.pitTransform end)
  box = ok and box or nil
  local last = #arrows
  if box and (status == 'called' or status == 'pitlane') then
    local index, off = nearest(box.position)
    if off < 25 then last = index end
  end
  render.setBlendMode(render.BlendMode.AlphaBlend)
  render.setCullMode(render.CullMode.None)
  render.setDepthMode(render.DepthMode.ReadOnlyLessEqual)
  for i = math.max(1, first), last do
    local a = arrows[i]
    local dx, dz = a.x - pos.x, a.z - pos.z
    local d = math.sqrt(dx * dx + dz * dz)
    if first > 1 and d > AHEAD then break end
    if d > BEHIND then
      for _, q in ipairs(shape(a)) do render.quad(q[1], q[2], q[3], q[4], color) end
    end
    if i - first > AHEAD / SPACING then break end
  end
  if box and (status == 'called' or status == 'pitlane') and box.position:distance(pos) < 200 then drawBox(box) end
end

return M
