-- Consumes quota for items Sentry writes itself, against the same counters Relay's
-- `relay-redis/src/scripts/is_rate_limited.lua` uses, so Relay's and Sentry's items share one
-- quota. Dimensioned (group_by) quotas are not supported.
--
-- ``KEYS`` (2 per quota):
--  * [string] Key of the counter.
--  * [string] Key of the refund counter.
--
-- ``ARGV`` (3 per quota):
--  * [number] Quota limit. ``-1`` for a quota that is counted but unlimited.
--  * [number] Absolute expiry of the counter, as a Unix timestamp in seconds.
--  * [number] Quantity to consume.
--
-- If no quota is exceeded, every counter is incremented. Otherwise nothing is, as in Relay.
-- Returns one value per quota: 1 if it rejected the quantity, else 0.
local NUM_KEYS = 2
local NUM_ARGS = 3

assert(#KEYS % NUM_KEYS == 0, "there must be 2 keys per quota")
assert(#ARGV % NUM_ARGS == 0, "there must be 3 args per quota")
assert(#KEYS / NUM_KEYS == #ARGV / NUM_ARGS, "incorrect number of keys and arguments provided")

local num_quotas = #KEYS / NUM_KEYS
local results = {}
local failed = false

for i = 0, num_quotas - 1 do
    local k = i * NUM_KEYS + 1
    local v = i * NUM_ARGS + 1
    local limit = tonumber(ARGV[v])
    local quantity = tonumber(ARGV[v + 2])
    local consumed = (tonumber(redis.call('GET', KEYS[k])) or 0)
        - (tonumber(redis.call('GET', KEYS[k + 1])) or 0)
    local rejected = limit >= 0 and consumed + quantity > limit
    failed = failed or rejected
    table.insert(results, rejected and 1 or 0)
end

if not failed then
    for i = 0, num_quotas - 1 do
        local k = i * NUM_KEYS + 1
        local v = i * NUM_ARGS + 1
        local quantity = tonumber(ARGV[v + 2])
        if quantity > 0 and redis.call('INCRBY', KEYS[k], quantity) == quantity then
            redis.call('EXPIREAT', KEYS[k], ARGV[v + 1])
        end
    end
end

return results
