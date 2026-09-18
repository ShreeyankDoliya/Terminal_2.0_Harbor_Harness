FROM debian:bookworm-slim
WORKDIR /app
COPY bin/leaker /usr/local/bin/leaker
RUN chmod +x /usr/local/bin/leaker
CMD ["/usr/local/bin/leaker"]
