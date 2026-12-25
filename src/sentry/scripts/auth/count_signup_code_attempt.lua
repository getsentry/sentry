-- Count one attempt against a signup verification code and return its stored fields.
-- Returns nil for an unknown or expired code without creating the key, so a
-- late attempt cannot leave behind a key that never expires.
assert(#KEYS == 1, "provide exactly one key")

local key = KEYS[1]
if redis.call("EXISTS", key) == 0 then
    return nil
end

local attempts = redis.call("HINCRBY", key, "attempts", 1)
local fields = redis.call("HMGET", key, "email", "code_hash")
return {attempts, fields[1], fields[2]}
