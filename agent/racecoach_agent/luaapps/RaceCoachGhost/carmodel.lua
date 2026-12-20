-- Model auta ustawiany w scenie przez RaceCoach: duch najlepszego przejazdu i auto w odtwarzanym przejeździe.

local M = {}

local side, down = vec3(1, 0, 0), vec3(0, -1, 0)
local wheelNames = { 'WHEEL_LF', 'WHEEL_RF', 'WHEEL_LR', 'WHEEL_RR' }
local rideHeight = nil

-- Wysokość punktu zerowego modelu nad asfaltem. Mierzona na własnym aucie tylko na postoju: w jeździe jego
-- podskoki na tarkach przenosiłyby się na ducha.
local function rideOffset()
  local car = ac.getCar(0)
  if car and (not rideHeight or car.speedKmh < 1) then
    local hit = physics.raycastTrack(car.position + vec3(0, 1, 0), down, 4)
    if hit ~= -1 and math.abs(hit - 1) < 0.8 then rideHeight = hit - 1 end
  end
  return rideHeight or 0
end

-- O ile zapisana wysokość (gra podaje środek ciężkości) leży nad punktem zerowym modelu: mediana wzdłuż trasy,
-- więc podskoki nadwozia zostają, a koła stoją na torze.
function M.recordedOffset(x, y, z)
  local found = {}
  for k = 1, 60 do
    local i = 1 + math.floor((#x - 1) * (k - 1) / 59)
    local hit = physics.raycastTrack(vec3(x[i], y[i] + 1, z[i]), down, 5)
    if hit ~= -1 then found[#found + 1] = hit - 1 end
  end
  if #found == 0 then return 0 end
  table.sort(found)
  return found[math.ceil(#found / 2)] - rideOffset()
end

local function hermite(a, b, va, vb, f, span)
  local f2, f3 = f * f, f * f * f
  return (2 * f3 - 3 * f2 + 1) * a + (f3 - 2 * f2 + f) * span * va + (3 * f2 - 2 * f3) * b + (f3 - f2) * span * vb
end

-- Gładka trasa w czasie: t rosnące, x/z pozycje, y wysokości (zapisane) albo heightAt(i) – przybliżona wysokość,
-- z której wysokość i pochylenie nawierzchni są mierzone raz na punkt. Zwraca funkcję pose(czas).
function M.path(t, x, z, y, heightAt)
  local n, index = #t, 1
  local heights, normals = {}, {}

  local function measure(i)
    if not normals[i] then
      local guess, normal = y and y[i] or heightAt(i), vec3(0, 1, 0)
      local hit = physics.raycastTrack(vec3(x[i], guess + 2, z[i]), down, 8, nil, normal)
      local ok = hit ~= -1 and normal.y > 0.7
      normals[i] = ok and normal:clone() or vec3(0, 1, 0)
      heights[i] = y and y[i] or (ok and guess + 2 - hit or guess) + rideOffset()
    end
    return heights[i], normals[i]
  end
  local function height(i)
    if y then return y[i] end
    local a, b, c = measure(math.max(1, i - 1)), measure(i), measure(math.min(n, i + 1))
    return (a + 2 * b + c) / 4
  end
  local function slope(v, i)
    local a, b = math.max(1, i - 1), math.min(n, i + 1)
    return (v(b) - v(a)) / math.max(1e-3, t[b] - t[a])
  end
  local function xAt(i) return x[i] end
  local function zAt(i) return z[i] end

  return function (time)
    if t[index] > time then index = 1 end
    if index < n - 64 and t[index + 64] < time then
      local lo, hi = 1, n
      while lo < hi do
        local mid = math.floor((lo + hi + 1) / 2)
        if t[mid] <= time then lo = mid else hi = mid - 1 end
      end
      index = lo
    end
    while index < n - 1 and t[index + 1] <= time do index = index + 1 end
    local i, j = index, math.min(n, index + 1)
    local span = t[j] - t[i]
    local f = span > 0 and math.clamp((time - t[i]) / span, 0, 1) or 0
    local function at(v) return hermite(v(i), v(j), slope(v, i), slope(v, j), f, span) end
    local _, ni = measure(i)
    local _, nj = measure(j)
    return vec3(at(xAt), at(height), at(zAt)), math.lerp(ni, nj, f), i, j, f
  end
end

local function skinTextures()
  local folder = ac.getFolder(ac.FolderID.ContentCars) .. '/' .. ac.getCarID(0) .. '/skins/' .. tostring(ac.getCarSkinID(0))
  local map = {}
  for _, name in ipairs(io.scanDir(folder, '*.dds') or {}) do map[name] = folder .. '/' .. name end
  return map
end

-- Duch: rysowany własnym shaderem, bo materiały aut różnie traktują przezroczystość (lakier wielu z nich jej nie ma).
-- Krawędzie są wyraźniejsze niż środek, więc widać kształt auta, a przez nie tor.
local ghostShader = [[
  float4 main(PS_IN pin) {
    float rim = 1 - abs(dot(normalize(pin.NormalW), normalize(pin.PosC)));
    float alpha = saturate(gOpacity * (0.6 + 1.4 * rim * rim));
    return pin.ApplyFog(float4(gColor.rgb * (0.7 + rim), alpha));
  }
]]
local ghostDraw = { mesh = nil, transform = 'original', textures = {}, values = { gOpacity = 0, gColor = rgbm(0.25, 0.75, 1, 1) }, shader = ghostShader }

-- style: 'ghost' – półprzezroczysta skorupa auta (rysuje ją draw), 'full' – pełne auto z malowaniem.
function M.create(name, style)
  local id = ac.getCarID(0)
  local folder = ac.getFolder(ac.FolderID.ContentCars) .. '/' .. id .. '/'
  local lods = ac.INIConfig.carData(0, 'lods.ini')
  local main = lods:get('LOD_0', 'FILE', id .. '.kn5')
  local self = { ready = false, failed = nil, visible = false, spin = 0, radius = 0.3, wheels = {} }
  local car = ac.getCar(0)
  if car and car.wheels[0].tyreRadius > 0.1 then self.radius = car.wheels[0].tyreRadius end
  local cars = ac.findNodes('carsRoot:yes')
  local root = cars:createBoundingSphereNode('RACECOACH_' .. name, 6)
  if not root then self.failed = 'brak węzła aut' return self end
  root:setVisible(false)

  local function loaded(err, model)
    if err and err ~= '' or not model then
      self.failed = tostring(err)
      ac.log('RaceCoach: nie wczytano modelu ' .. name .. ': ' .. self.failed)
      return
    end
    if style == 'ghost' then
      self.meshes = model:findMeshes('?')
      model:setShadows(false)
    else
      model:applySkin(skinTextures())
    end
    for i, wheel in ipairs(wheelNames) do
      local node = model:findNodes(wheel)
      if not node:empty() then self.wheels[i] = node end
    end
    -- Auto ma dwa kokpity: dokładny, widziany z fotela, i uproszczony, widziany z zewnątrz.
    self.inside, self.outside = model:findNodes('COCKPIT_HR'), model:findNodes('COCKPIT_LR')
    self.column = model:findNodes('STEER_HR')
    self.ready = true
    self.interior(false)
  end

  -- Dla ducha wystarczy uproszczony model z daleka: nie zasłania i nie kosztuje.
  local simple = style == 'ghost' and (lods:get('LOD_1', 'FILE', '')) or ''
  if simple ~= '' and io.fileExists(folder .. simple) then
    root:loadKN5LODAsync(folder .. simple, folder .. main, loaded)
  else
    root:loadKN5Async(folder .. main, loaded)
  end

  -- Duch, z render.on('main.root.transparent'). Pierwsze przejście zapisuje samą głębię (krycie 0), drugie koloruje tylko
  -- najbliższą powierzchnię – wnętrze i tylne ściany auta nigdy nie są widoczne. Ukryty model nie rysuje się wcale,
  -- dlatego jest pokazany tylko na czas tych dwóch przejść (inaczej gra dorysowałaby go zwykłymi materiałami).
  function self.draw(opacity)
    if not self.ready or not self.visible or opacity <= 0 then return end
    ghostDraw.mesh = self.meshes
    root:setVisible(true)
    render.setBlendMode(render.BlendMode.AlphaBlend)
    render.setCullMode(render.CullMode.None)
    render.setDepthMode(render.DepthMode.Normal)
    ghostDraw.values.gOpacity = 0
    render.mesh(ghostDraw)
    render.setDepthMode(render.DepthMode.ReadOnlyLessEqual)
    ghostDraw.values.gOpacity = opacity
    render.mesh(ghostDraw)
    root:setVisible(false)
  end

  function self.show(visible)
    visible = visible and self.ready
    if visible ~= self.visible then
      self.visible = visible
      if style ~= 'ghost' then root:setVisible(visible) end
    end
  end

  -- distance: droga od ostatniej klatki (m), steer: kąt kół przednich (rad, + w prawo)
  function self.place(pos, look, up, distance, steer)
    root:setPosition(pos):setOrientation(look, up)
    self.spin = (self.spin + (distance or 0) / self.radius) % (2 * math.pi)
    for i, node in pairs(self.wheels) do
      local angle = i <= 2 and (steer or 0) or 0
      node:setOrientation(vec3(math.sin(angle), 0, math.cos(angle)), vec3(0, 1, 0))
      node:rotate(side, self.spin)
    end
  end

  local within = nil
  function self.interior(on)
    if within == on or not self.ready then return end
    within = on
    if self.inside:empty() then return end
    self.inside:setVisible(on)
    self.outside:setVisible(not on)
  end

  -- Kierownica w kokpicie, angle w radianach (+ w prawo).
  local turned = 0
  function self.steer(angle)
    if not self.ready or self.column:empty() then return end
    self.column:rotate(vec3(0, 0, 1), turned - angle)      -- przyrost, bo kolumna ma własne pochylenie
    turned = angle
  end

  function self.dispose()
    root:dispose()
  end
  return self
end

return M
