"""
AgriSaathi - Model Evaluation and Reporting Script
Generates publication-quality diagnostic performance figures and classification metrics
for the multi-plant disease recognition CNN model.
"""

import os
import sys
import json
import argparse
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import seaborn as sns
from sklearn.metrics import confusion_matrix, classification_report, f1_score
import tensorflow as tf


def parse_args():
    parser = argparse.ArgumentParser(
        description="Generate evaluation reports and figures for the AgriSaathi plant disease model."
    )
    parser.add_argument(
        "--model",
        type=str,
        default="ml/saved_models/full_plant_disease_model.keras",
        help="Path to the saved Keras model file (.keras)"
    )
    parser.add_argument(
        "--data",
        type=str,
        required=True,
        help="Path to the held-out test dataset directory (one subfolder per class)"
    )
    parser.add_argument(
        "--classes",
        type=str,
        default="ml/saved_models/class_mapping.json",
        help="Path to class_mapping.json"
    )
    parser.add_argument(
        "--history",
        type=str,
        default=None,
        help="Optional path to training history JSON file for plotting learning curves"
    )
    parser.add_argument(
        "--out",
        type=str,
        default="reports/figures",
        help="Output directory to save generated plots and classification report"
    )
    return parser.parse_args()


def load_class_names(classes_path):
    """
    Load ordered class names from class mapping JSON.
    Supports:
      1. {"class_names": ["Apple___Apple_scab", ...]}
      2. {"0": "Apple___Apple_scab", "1": "Apple___Black_rot", ...}
      3. {"Apple___Apple_scab": 0, "Apple___Black_rot": 1, ...}
      4. ["Apple___Apple_scab", ...]
    """
    if not os.path.exists(classes_path):
        raise FileNotFoundError(f"Class mapping file not found at: {classes_path}")

    with open(classes_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    # Format 1: {"class_names": [...]}
    if isinstance(data, dict) and "class_names" in data:
        return list(data["class_names"])

    # Format 2: Direct list
    if isinstance(data, list):
        return [str(x) for x in data]

    # Formats 3 & 4: Dictionary mappings
    if isinstance(data, dict):
        # Format 3: {"0": "Apple___Apple_scab", ...}
        try:
            sorted_items = sorted(data.items(), key=lambda item: int(item[0]))
            return [str(v) for _, v in sorted_items]
        except (ValueError, TypeError):
            pass

        # Format 4: {"Apple___Apple_scab": 0, ...}
        try:
            sorted_by_val = sorted(data.items(), key=lambda item: int(item[1]))
            return [str(k) for k, _ in sorted_by_val]
        except (ValueError, TypeError):
            pass

        # Fallback: Alphabetical keys
        return sorted([str(k) for k in data.keys()])

    raise ValueError(f"Unsupported class mapping JSON format in: {classes_path}")


def get_crop_from_class(class_name):
    """Extract human-readable crop name from class string (e.g. Tomato___Early_blight -> Tomato)."""
    if "___" in class_name:
        raw_crop = class_name.split("___")[0]
    else:
        raw_crop = class_name.split("_")[0]
    return raw_crop.replace("_", " ").strip()


def plot_box_confidence_by_crop(df, out_path):
    """Generate box plot of top-1 confidence grouped by crop and split by Correct / Incorrect."""
    plt.figure(figsize=(14, 7))
    palette = {"Correct": "#27ae60", "Incorrect": "#e74c3c"}
    
    # Sort crops alphabetically for consistent presentation
    crop_order = sorted(df["Crop"].unique())
    
    ax = sns.boxplot(
        data=df,
        x="Crop",
        y="Confidence",
        hue="Classification",
        order=crop_order,
        palette=palette,
        linewidth=1.2,
        fliersize=3
    )
    
    plt.title("Top-1 Confidence Distribution by Crop Species (Correct vs. Incorrect)", fontsize=14, fontweight="bold", pad=12)
    plt.xlabel("Crop Variety / Species", fontsize=12, fontweight="semibold")
    plt.ylabel("Top-1 Prediction Confidence", fontsize=12, fontweight="semibold")
    plt.xticks(rotation=45, ha="right", fontsize=10)
    plt.ylim(-0.05, 1.05)
    plt.grid(axis="y", linestyle="--", alpha=0.5)
    plt.legend(title="Outcome", title_fontsize="10", loc="lower left", framealpha=0.9)
    plt.tight_layout()
    plt.savefig(out_path, dpi=300)
    plt.close()


def plot_box_confidence_by_class(df, class_names, out_path):
    """Generate horizontal box plot of top-1 confidence per predicted class."""
    plt.figure(figsize=(13, 16))
    
    # Keep classes that actually appeared in predictions, ordered as in class_names
    present_classes = [c for c in class_names if c in df["Predicted_Class"].values]
    if not present_classes:
        present_classes = class_names

    sns.boxplot(
        data=df,
        y="Predicted_Class",
        x="Confidence",
        order=present_classes,
        color="#3498db",
        linewidth=1.1,
        fliersize=2.5
    )
    
    plt.title("Top-1 Confidence Distribution per Predicted Condition Class", fontsize=14, fontweight="bold", pad=12)
    plt.xlabel("Top-1 Confidence Score", fontsize=12, fontweight="semibold")
    plt.ylabel("Predicted Condition Class", fontsize=12, fontweight="semibold")
    plt.yticks(fontsize=9)
    plt.xlim(-0.05, 1.05)
    plt.grid(axis="x", linestyle="--", alpha=0.5)
    plt.tight_layout()
    plt.savefig(out_path, dpi=300)
    plt.close()


def plot_confusion_matrix(cm, class_names, out_path):
    """Generate 38x38 confusion matrix heatmap labelled with class names."""
    plt.figure(figsize=(24, 20))
    sns.heatmap(
        cm,
        annot=True,
        fmt="d",
        cmap="Blues",
        xticklabels=class_names,
        yticklabels=class_names,
        cbar_kws={"label": "Number of Samples"}
    )
    plt.title("Confusion Matrix - Multi-Class Plant Disease Recognition (38 Classes)", fontsize=16, fontweight="bold", pad=16)
    plt.xlabel("Predicted Label", fontsize=13, fontweight="semibold", labelpad=10)
    plt.ylabel("Ground Truth Label", fontsize=13, fontweight="semibold", labelpad=10)
    plt.xticks(rotation=90, fontsize=8)
    plt.yticks(rotation=0, fontsize=8)
    plt.tight_layout()
    plt.savefig(out_path, dpi=300)
    plt.close()


def plot_f1_per_class(f1_scores, class_names, out_path):
    """Generate horizontal bar chart of per-class F1-score sorted in ascending order."""
    paired = sorted(zip(class_names, f1_scores), key=lambda x: x[1])
    sorted_classes, sorted_f1 = zip(*paired)

    plt.figure(figsize=(12, 14))
    bars = plt.barh(range(len(sorted_classes)), sorted_f1, color="#2ecc71", edgecolor="#27ae60", alpha=0.9)
    plt.yticks(range(len(sorted_classes)), sorted_classes, fontsize=9)
    plt.xlabel("F1-Score", fontsize=12, fontweight="semibold")
    plt.title("Per-Class F1-Score Performance (Sorted Ascending)", fontsize=14, fontweight="bold", pad=12)
    plt.xlim(0.0, 1.08)
    plt.grid(axis="x", linestyle="--", alpha=0.5)

    for bar, val in zip(bars, sorted_f1):
        plt.text(val + 0.01, bar.get_y() + bar.get_height() / 2, f"{val:.3f}", va="center", fontsize=8, color="#2c3e50")

    plt.tight_layout()
    plt.savefig(out_path, dpi=300)
    plt.close()


def plot_training_curves(history_path, out_path):
    """Plot accuracy and loss curves vs epoch from a history JSON file."""
    with open(history_path, "r", encoding="utf-8") as f:
        history = json.load(f)

    # Normalize keys if different naming conventions were used
    acc = history.get("accuracy") or history.get("acc")
    val_acc = history.get("val_accuracy") or history.get("val_acc")
    loss = history.get("loss")
    val_loss = history.get("val_loss")

    epochs = range(1, len(loss) + 1) if loss else []

    fig, axes = plt.subplots(1, 2, figsize=(14, 5))

    # Accuracy subplot
    if acc:
        axes[0].plot(epochs, acc, label="Training Accuracy", color="#2980b9", linewidth=2)
    if val_acc:
        axes[0].plot(epochs, val_acc, label="Validation Accuracy", color="#e67e22", linewidth=2, linestyle="--")
    axes[0].set_title("Training & Validation Accuracy vs. Epoch", fontsize=12, fontweight="bold")
    axes[0].set_xlabel("Epoch", fontsize=10)
    axes[0].set_ylabel("Accuracy", fontsize=10)
    axes[0].grid(True, linestyle="--", alpha=0.5)
    axes[0].legend(loc="lower right")

    # Loss subplot
    if loss:
        axes[1].plot(epochs, loss, label="Training Loss", color="#c0392b", linewidth=2)
    if val_loss:
        axes[1].plot(epochs, val_loss, label="Validation Loss", color="#8e44ad", linewidth=2, linestyle="--")
    axes[1].set_title("Training & Validation Loss vs. Epoch", fontsize=12, fontweight="bold")
    axes[1].set_xlabel("Epoch", fontsize=10)
    axes[1].set_ylabel("Loss", fontsize=10)
    axes[1].grid(True, linestyle="--", alpha=0.5)
    axes[1].legend(loc="upper right")

    plt.suptitle("Model Training History Curves", fontsize=14, fontweight="bold", y=1.02)
    plt.tight_layout()
    plt.savefig(out_path, dpi=300)
    plt.close()


def main():
    args = parse_args()

    # Step 1: Verify output directory
    os.makedirs(args.out, exist_ok=True)
    generated_files = []

    # Step 2: Load class names
    print(f"[1/6] Loading class names from: {args.classes}")
    class_names = load_class_names(args.classes)
    num_classes = len(class_names)
    print(f"      Loaded {num_classes} classes.")

    # Step 3: Load saved Keras model
    print(f"[2/6] Loading Keras model from: {args.model}")
    if not os.path.exists(args.model):
        raise FileNotFoundError(f"Model file not found at: {args.model}")
    model = tf.keras.models.load_model(args.model)
    print(f"      Model input shape: {model.input_shape}")
    print(f"      Model output shape: {model.output_shape}")

    # Step 4: Load held-out test dataset
    print(f"[3/6] Loading test dataset from: {args.data}")
    if not os.path.exists(args.data):
        raise FileNotFoundError(f"Test data directory not found at: {args.data}")

    # Inspect test directory subfolders
    subdirs = sorted([d for d in os.listdir(args.data) if os.path.isdir(os.path.join(args.data, d))])
    if set(class_names).issubset(set(subdirs)):
        target_classes = class_names
    else:
        target_classes = None

    test_ds = tf.keras.utils.image_dataset_from_directory(
        args.data,
        class_names=target_classes,
        image_size=(128, 128),
        batch_size=32,
        shuffle=False
    )

    # Step 5: Gather true labels
    y_true_batches = []
    for _, labels in test_ds:
        y_true_batches.append(labels.numpy())
    y_true = np.concatenate(y_true_batches, axis=0)
    print(f"      Total test samples: {len(y_true)}")

    # Step 6: Model Inference
    # =========================================================================
    # PREPROCESSING: must match training
    # In the training pipeline (run_full_pipeline.py), images loaded via
    # tf.keras.utils.image_dataset_from_directory retain their raw [0, 255]
    # pixel values because the Sequential model contains `layers.Rescaling(1./255)`
    # as its very first internal layer. Therefore, NO external pixel division
    # is applied here to avoid double-rescaling.
    # =========================================================================
    print("[4/6] Running model prediction on test dataset...")
    y_pred_probs = model.predict(test_ds, verbose=1)
    y_pred = np.argmax(y_pred_probs, axis=1)
    top1_conf = np.max(y_pred_probs, axis=1)

    # Build evaluation DataFrame
    true_labels_str = [class_names[i] if i < len(class_names) else f"Class_{i}" for i in y_true]
    pred_labels_str = [class_names[i] if i < len(class_names) else f"Class_{i}" for i in y_pred]
    is_correct = (y_true == y_pred)
    crop_names = [get_crop_from_class(c) for c in true_labels_str]

    df_results = pd.DataFrame({
        "True_Class": true_labels_str,
        "Predicted_Class": pred_labels_str,
        "Crop": crop_names,
        "Confidence": top1_conf,
        "Classification": np.where(is_correct, "Correct", "Incorrect")
    })

    overall_acc = np.mean(is_correct) * 100.0
    print(f"      Overall Test Accuracy: {overall_acc:.2f}%")

    # Step 7: Generate Visualizations & Reports
    print(f"[5/6] Generating reports and plots in '{args.out}'...")

    # 1. box_confidence_by_crop.png
    box_crop_file = os.path.join(args.out, "box_confidence_by_crop.png")
    plot_box_confidence_by_crop(df_results, box_crop_file)
    generated_files.append(box_crop_file)

    # 2. box_confidence_by_class.png
    box_class_file = os.path.join(args.out, "box_confidence_by_class.png")
    plot_box_confidence_by_class(df_results, class_names, box_class_file)
    generated_files.append(box_class_file)

    # 3. confusion_matrix.png
    cm = confusion_matrix(y_true, y_pred, labels=list(range(num_classes)))
    cm_file = os.path.join(args.out, "confusion_matrix.png")
    plot_confusion_matrix(cm, class_names, cm_file)
    generated_files.append(cm_file)

    # 4. f1_per_class.png
    f1_scores = f1_score(y_true, y_pred, labels=list(range(num_classes)), average=None, zero_division=0)
    f1_file = os.path.join(args.out, "f1_per_class.png")
    plot_f1_per_class(f1_scores, class_names, f1_file)
    generated_files.append(f1_file)

    # 5. training_curves.png (only if --history is provided and exists)
    if args.history:
        if os.path.exists(args.history):
            curves_file = os.path.join(args.out, "training_curves.png")
            plot_training_curves(args.history, curves_file)
            generated_files.append(curves_file)
        else:
            print(f"      Warning: --history was specified but file '{args.history}' was not found. Skipping training_curves.png.")

    # 6. classification_report.txt
    report_text = classification_report(
        y_true,
        y_pred,
        labels=list(range(num_classes)),
        target_names=class_names,
        digits=4,
        zero_division=0
    )
    report_file = os.path.join(args.out, "classification_report.txt")
    with open(report_file, "w", encoding="utf-8") as f:
        f.write("=" * 80 + "\n")
        f.write("  AgriSaathi Plant Disease Recognition Model - Classification Report\n")
        f.write("=" * 80 + "\n\n")
        f.write(f"Model File:    {args.model}\n")
        f.write(f"Test Dataset:  {args.data}\n")
        f.write(f"Class Mapping: {args.classes}\n")
        f.write(f"Test Accuracy: {overall_acc:.2f}%\n\n")
        f.write(report_text)
        f.write("\n")
    generated_files.append(report_file)

    # Step 8: Print list of files written
    print("\n[6/6] Reporting Complete! Generated output files:")
    for path in generated_files:
        print(f"  - {path}")


if __name__ == "__main__":
    main()
