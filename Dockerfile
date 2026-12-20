# The langbench toolchain image plus the Zepto compiler (built by image.sh).
FROM langbench-toolchains:2026.12
COPY zepto /usr/local/bin/zepto
# Compile the Go standard library once, so the first program builds as fast as the others.
RUN CGO_ENABLED=0 go build -trimpath std && printf 'fn main() { print("ok") }\n' > /tmp/w.zepto && zepto run /tmp/w.zepto && rm /tmp/w.zepto && chmod -R a+rwX /var/cache/langbench
