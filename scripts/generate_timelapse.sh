#!/usr/bin/env bash
set -e

# K2 Plus Hub - Timelapse Generator
# Generates video from snapshot sequences

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SNAPSHOTS_DIR="${SNAPSHOTS_DIR:-../snapshots}"

show_help() {
    echo "K2 Plus Hub - Timelapse Generator"
    echo ""
    echo "Usage: ./generate_timelapse.sh [options] <job_id|latest>"
    echo ""
    echo "Options:"
    echo "  -o, --output FILE    Output filename (default: timelapse_JOB_ID.mp4)"
    echo "  -f, --fps FPS        Frames per second (default: 30)"
    echo "  -q, --quality QUAL   Quality 1-31, lower is better (default: 20)"
    echo "  -r, --resolution RES Resolution WxH (default: 1920x1080)"
    echo "  -h, --help           Show this help"
    echo ""
    echo "Examples:"
    echo "  ./generate_timelapse.sh latest"
    echo "  ./generate_timelapse.sh abc123-def456 -f 60 -q 15"
    echo "  ./generate_timelapse.sh latest -o my_print.mp4"
}

# Default settings
FPS=30
QUALITY=20
RESOLUTION="1920x1080"
OUTPUT=""
JOB_ID=""

# Parse arguments
while [[ $# -gt 0 ]]; do
    case $1 in
        -o|--output)
            OUTPUT="$2"
            shift 2
            ;;
        -f|--fps)
            FPS="$2"
            shift 2
            ;;
        -q|--quality)
            QUALITY="$2"
            shift 2
            ;;
        -r|--resolution)
            RESOLUTION="$2"
            shift 2
            ;;
        -h|--help)
            show_help
            exit 0
            ;;
        *)
            JOB_ID="$1"
            shift
            ;;
    esac
done

# Check if job_id provided
if [ -z "$JOB_ID" ]; then
    echo "Error: Please provide a job_id or 'latest'"
    echo ""
    show_help
    exit 1
fi

# Navigate to project root
cd "$SCRIPT_DIR/.."

# Check if ffmpeg is available in docker
if ! docker compose exec camera which ffmpeg >/dev/null 2>&1; then
    echo "⚠️  ffmpeg not found in camera container, installing..."
    docker compose exec camera apt-get update
    docker compose exec camera apt-get install -y ffmpeg
fi

# Get timelapse directory
if [ "$JOB_ID" = "latest" ]; then
    echo "🔍 Finding latest print job..."
    TIMELAPSE_DIR=$(docker compose exec -T camera find /snapshots/timelapse -mindepth 1 -maxdepth 1 -type d -printf '%T+ %p\n' | sort -r | head -1 | cut -d' ' -f2)
    
    if [ -z "$TIMELAPSE_DIR" ]; then
        echo "❌ No timelapse folders found"
        exit 1
    fi
    
    JOB_ID=$(basename "$TIMELAPSE_DIR")
    echo "✅ Found latest job: $JOB_ID"
else
    TIMELAPSE_DIR="/snapshots/timelapse/$JOB_ID"
fi

# Check if directory exists
if ! docker compose exec camera test -d "$TIMELAPSE_DIR" 2>/dev/null; then
    echo "❌ Timelapse directory not found: $TIMELAPSE_DIR"
    exit 1
fi

# Count images
IMAGE_COUNT=$(docker compose exec -T camera find "$TIMELAPSE_DIR" -name "*.jpg" | wc -l)

if [ "$IMAGE_COUNT" -lt 2 ]; then
    echo "❌ Not enough images found ($IMAGE_COUNT). Need at least 2 images."
    exit 1
fi

echo "📸 Found $IMAGE_COUNT images"

# Set output filename
if [ -z "$OUTPUT" ]; then
    OUTPUT="timelapse_${JOB_ID}.mp4"
fi

echo "🎬 Generating timelapse..."
echo "   FPS: $FPS"
echo "   Quality: $QUALITY"
echo "   Resolution: $RESOLUTION"
echo "   Output: $OUTPUT"

# Generate timelapse inside container
docker compose exec camera bash -c "cd $TIMELAPSE_DIR && \
    ffmpeg -y \
    -framerate $FPS \
    -pattern_type glob -i '*.jpg' \
    -c:v libx264 \
    -crf $QUALITY \
    -vf 'scale=$RESOLUTION:force_original_aspect_ratio=decrease,pad=$RESOLUTION:(ow-iw)/2:(oh-ih)/2' \
    -pix_fmt yuv420p \
    -movflags +faststart \
    /snapshots/$OUTPUT"

# Copy to host
docker compose cp camera:/snapshots/$OUTPUT ./$OUTPUT

echo ""
echo "✅ Timelapse created: $OUTPUT"
echo "   Duration: ~$(echo "scale=2; $IMAGE_COUNT / $FPS" | bc)s"
echo ""
