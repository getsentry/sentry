-- Move ARGV[2..] from KEYS[1] to the front of KEYS[2]. ARGV[1]: TTL for KEYS[2].
assert(#KEYS == 2, "provide the list to take from and the list to add to")
assert(#ARGV >= 2, "provide a TTL and at least one item")

for i = 2, #ARGV do
    redis.call("LREM", KEYS[1], 1, ARGV[i])
end
for i = #ARGV, 2, -1 do
    redis.call("LPUSH", KEYS[2], ARGV[i])
end
redis.call("EXPIRE", KEYS[2], ARGV[1])
return #ARGV - 1
