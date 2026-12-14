-- Read all KEYS in one step.
assert(#KEYS >= 1, "provide at least one list to read")

local lists = {}
for i, key in ipairs(KEYS) do
    lists[i] = redis.call("LRANGE", key, 0, -1)
end
return lists
