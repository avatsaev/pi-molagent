# pi-molagent website — static site served by nginx-alpine
#
# Build:
#   docker build -t pi-molagent-site .
# Run:
#   docker run --rm -p 8080:80 pi-molagent-site
# Then open http://localhost:8080

FROM nginx:1.27-alpine

# Drop default site
RUN rm -rf /usr/share/nginx/html/*

# Copy static assets (index.html, docs.html, install.sh, assets/, docs/)
COPY index.html docs.html install.sh /usr/share/nginx/html/
COPY assets /usr/share/nginx/html/assets
COPY docs   /usr/share/nginx/html/docs

# Custom nginx config: gzip, cache headers, SPA-style fallback
COPY nginx.conf /etc/nginx/conf.d/default.conf

# Healthcheck
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
  CMD wget -qO- http://127.0.0.1/ >/dev/null || exit 1

EXPOSE 80

CMD ["nginx", "-g", "daemon off;"]
