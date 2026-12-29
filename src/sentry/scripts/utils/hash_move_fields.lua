-- For each (field, target, sign) in ARGV, delete the field from the hash and add
-- sign * its value to target. A field that's already gone moves nothing, so a
-- resent call changes nothing. Returns how many fields moved.
assert(#KEYS == 1, "provide exactly one hash key")
assert(#ARGV % 3 == 0, "provide field, target and sign triples")

local key = KEYS[1]
local moved = 0
for i = 1, #ARGV, 3 do
    local value = redis.call("HGET", key, ARGV[i])
    if value then
        redis.call("HDEL", key, ARGV[i])
        local delta = tonumber(ARGV[i + 2]) * tonumber(value)
        -- Lua makes -1 * 0 into -0, and HINCRBY rejects "-0".
        if delta == 0 then
            delta = 0
        end
        redis.call("HINCRBY", key, ARGV[i + 1], delta)
        moved = moved + 1
    end
end
return moved
