import sys
data = sys.stdin.buffer.read()
for i in range(0, len(data) - len(data) % 4, 4):
    print(data[i:i+4][::-1].hex())
