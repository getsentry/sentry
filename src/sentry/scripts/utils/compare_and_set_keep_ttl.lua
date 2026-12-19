-- Replace a key's value only if it is still the value the caller read before. The key keeps
-- the expiry it already has.
-- Returns 1 when the key was set and 0 when the current value did not match.
assert(#KEYS == 1, "provide exactly one key")
assert(#ARGV == 2, "provide an expected value and a new value")

local key = KEYS[1]
if redis.call("GET", key) ~= ARGV[1] then
    return 0
end

local ttl = redis.call("PTTL", key)
if ttl <= 0 then
    return 0
end

redis.call("SET", key, ARGV[2], "PX", ttl)
return 1
