import os
import base64
import tempfile
import threading
from flask import Flask, render_template, request, jsonify
from loader import load_csvs
from cleaner import clean_all
from analyzer import analyze_all
from visualizer import visualize_all

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024  # 10 MB per request

# pyplot keeps global state, so only one request may draw at a time
plot_lock = threading.Lock()

def encode_image(path: str) -> str:
    """Convert a plot image to base64 for embedding in HTML."""
    with open(path, "rb") as f:
        return base64.b64encode(f.read()).decode("utf-8")



@app.route("/")
def index():
    return render_template("index.html")

@app.route("/analyze", methods=["POST"])
def analyze():
    files = [f for f in request.files.getlist("files") if f.filename.lower().endswith(".csv")]
    if not files:
        return jsonify({"error": "No CSV files uploaded"}), 400

    # Each request gets its own folders, deleted when it finishes
    with tempfile.TemporaryDirectory() as upload_dir, tempfile.TemporaryDirectory() as plot_dir:
        return jsonify(run_pipeline(files, upload_dir, plot_dir))

@app.errorhandler(413)
def too_large(error):
    return jsonify({"error": "Upload is over the 10 MB limit"}), 413

def run_pipeline(files, upload_dir: str, plot_dir: str) -> list[dict]:
    """Save, clean, analyze and chart the uploaded files."""
    # Save under our own names: the uploaded name is untrusted and only used for display
    display_names = {}
    for i, file in enumerate(files):
        stored_name = f"{i:04d}.csv"
        display_names[stored_name] = file.filename
        file.save(os.path.join(upload_dir, stored_name))

    # Run pipeline
    data = load_csvs(upload_dir)
    cleaned = clean_all(data)
    analyze_all(cleaned)
    with plot_lock:
        visualize_all(cleaned, plot_dir)

    # Build response
    response = []
    for filename, df in sorted(cleaned.items()):
        file_result = {"filename": display_names[filename]}

        # Cleaning summary
        file_result["shape"] = {"rows": df.shape[0], "cols": df.shape[1]}

        # Summary stats
        summary = df.select_dtypes(include="number").describe().round(3)
        # NaN is not valid JSON, so send null instead
        file_result["summary"] = summary.astype(object).where(summary.notna(), None).to_dict()

        # Top 5 value counts per categorical column
        cat_cols = df.select_dtypes(include="object").columns.tolist()
        value_counts = {}
        for col in cat_cols:
            value_counts[col] = df[col].value_counts().head(5).to_dict()
        file_result["value_counts"] = value_counts

        # Charts — grab all plots generated for this file
        charts = []
        for plot_file in sorted(os.listdir(plot_dir)):
            if plot_file.startswith(filename) and plot_file.endswith(".png"):
                plot_path = os.path.join(plot_dir, plot_file)
                charts.append(encode_image(plot_path))
        file_result["charts"] = charts

        response.append(file_result)

    return response

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
