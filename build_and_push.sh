#!/bin/bash

# Build and push K2 Plus Hub images to Docker Hub
# Usage: ./build_and_push.sh [version]
# Default version: latest

set -e

VERSION="${1:-latest}"
DOCKER_USER="sedorix"
PROJECT_NAME="k2plus-hub"

echo "🚀 Building and pushing K2 Plus Hub images (version: $VERSION)"
echo "Docker user: $DOCKER_USER"
echo ""
# Setup buildx for multi-platform builds
echo "📋 Setting up Docker buildx for multi-platform builds..."
docker buildx create --name k2plus-builder --use --bootstrap 2>/dev/null || docker buildx use k2plus-builder || true
echo ""
# Array of services to build
SERVICES=("collector" "camera" "api" "webui")

for SERVICE in "${SERVICES[@]}"; do
    IMAGE_NAME="$DOCKER_USER/$PROJECT_NAME-$SERVICE"
    echo "📦 Building $SERVICE for linux/amd64 and linux/arm64..."
    docker buildx build \
        --platform linux/amd64,linux/arm64 \
        -t "$IMAGE_NAME:$VERSION" \
        -t "$IMAGE_NAME:latest" \
        --push \
        "./$SERVICE"
    
    echo "✅ $SERVICE done!"
    echo ""
done

echo "🎉 All images built and pushed successfully!"
echo ""
echo "Images pushed:"
for SERVICE in "${SERVICES[@]}"; do
    echo "  - $DOCKER_USER/$PROJECT_NAME-$SERVICE:$VERSION"
done
echo ""
echo "To use these images, update compose.yaml with:"
echo "  image: $DOCKER_USER/$PROJECT_NAME-<service>:$VERSION"
