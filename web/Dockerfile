# Toolchains plus what web services need: SQLite and bcrypt for Go, FastAPI for Python.
FROM langbench-toolchains:2026.12
RUN python3 -m pip install --no-cache-dir --root-user-action=ignore fastapi uvicorn python-multipart
COPY go /opt/webgo
RUN cd /opt/webgo && go mod init service && go get modernc.org/sqlite golang.org/x/crypto/bcrypt && go mod tidy \
 && CGO_ENABLED=0 go build -trimpath -o /tmp/t . && /tmp/t && rm /tmp/t main.go && chmod -R a+rX /opt/webgo && chmod -R a+rwX /var/cache/langbench
ENV GOFLAGS=-mod=mod GOPROXY=off GONOSUMDB=* GONOSUMCHECK=1
