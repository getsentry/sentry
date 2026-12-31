-- Move every item from KEYS[1] to the end of KEYS[2]. ARGV[1]: TTL for KEYS[2].
assert(#KEYS == 2, "provide the list to drain and the list to append to")

local items = redis.call("LRANGE", KEYS[1], 0, -1)
if #items > 0 then
    for _, item in ipairs(items) do
        redis.call("RPUSH", KEYS[2], item)
    end
    redis.call("EXPIRE", KEYS[2], ARGV[1])
    redis.call("DEL", KEYS[1])
end
return items
