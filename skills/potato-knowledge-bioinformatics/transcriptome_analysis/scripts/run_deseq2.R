#!/usr/bin/env Rscript
# Fit all samples once. Each requested contrast uses the same design and size factors.
args <- commandArgs(trailingOnly = TRUE)
if (length(args) != 7L) {
  stop("Expected counts, design.tsv, contrasts.tsv, alpha, min_abs_log2fc, min_total_count and shared")
}
alpha <- as.numeric(args[4])
lfc <- as.numeric(args[5])
minimum <- as.numeric(args[6])
shared <- as.logical(as.integer(args[7]))
stopifnot(is.finite(alpha), alpha > 0, alpha < 1, is.finite(lfc), lfc >= 0,
          is.finite(minimum), minimum >= 0, !is.na(shared))
outdir <- "03-deseq2"
dir.create(outdir, showWarnings = FALSE, recursive = TRUE)

read_table <- function(path, sep = "\t") {
  read.table(path, sep = sep, header = TRUE, row.names = NULL, check.names = FALSE,
             colClasses = "character", quote = "\"", comment.char = "", na.strings = NULL,
             fileEncoding = "UTF-8-BOM")
}
write_tsv <- function(data, path) {
  write.table(data, path, sep = "\t", quote = FALSE, row.names = FALSE, na = "NA")
}
design <- read_table(args[2])
comparisons <- read_table(args[3])
stopifnot(identical(names(design)[1:2], c("sample", "group")),
          !anyDuplicated(design$sample), all(nzchar(design$sample)),
          nrow(comparisons) > 0, !anyDuplicated(comparisons$name),
          all(comparisons$numerator %in% design$group),
          all(comparisons$denominator %in% design$group),
          all(comparisons$numerator != comparisons$denominator))
if (shared && nrow(comparisons) < 2) stop("At least two contrasts required for shared changes")

# Keep identifiers as strings, including leading zeros. Never intersect mismatched samples.
first <- readLines(args[1], n = 1L, warn = FALSE)
raw <- read_table(args[1], if (grepl("\t", first, fixed = TRUE)) "\t" else ",")
genes <- raw[[1]]
samples <- names(raw)[-1]
if (!length(genes) || any(!nzchar(genes)) || anyDuplicated(genes)) {
  stop("Expected unique, nonempty gene IDs in the first column")
}
if (anyDuplicated(samples) || !setequal(samples, design$sample)) {
  stop("Count columns must match the sample sheet exactly. Missing: ",
       paste(setdiff(design$sample, samples), collapse = ", "),
       ". Unexpected: ", paste(setdiff(samples, design$sample), collapse = ", "))
}
y <- as.matrix(raw[, match(design$sample, samples) + 1L, drop = FALSE])
rownames(y) <- genes
storage.mode(y) <- "double"
if (any(!is.finite(y)) || any(y < 0 | y > .Machine$integer.max | y != floor(y))) {
  stop("Expected finite nonnegative integer counts. Do not round transformed values or TPM.")
}
storage.mode(y) <- "integer"
stopifnot(identical(colnames(y), design$sample))

# Stable internal factor labels avoid collisions between e.g. A-B and A.B in DESeq2.
# Fit depends only on the sample design. Changing the comparison list (including
# its first denominator) must never reparameterize this model.
levels_group <- unique(design$group)
group_code <- function(x) paste0("g", match(x, levels_group))
metadata <- data.frame(row.names = design$sample)
covariates <- names(design)[-(1:2)]
for (i in seq_along(covariates)) {
  values <- design[[covariates[i]]]
  if (length(unique(values)) < 2L) stop("Constant covariate: ", covariates[i])
  metadata[[paste0("block", i)]] <- factor(match(values, unique(values)))
}
formula <- reformulate(c(names(metadata), "group"))
metadata$group <- factor(group_code(design$group), levels = group_code(levels_group))
model <- model.matrix(formula, metadata)
if (qr(model)$rank < ncol(model)) {
  stop("Confounded or redundant design. The requested effects cannot be estimated separately.")
}
if (nrow(model) <= ncol(model)) {
  stop("No residual degrees of freedom. Check independent samples and blocking factors.")
}
if (any(table(design$group) < 2L)) {
  warning("At least one group has a single sample. There is no within-group replication for that group.")
}
message("Samples per group")
print(table(design$group))
message("Categorical design ~ ", paste(c(covariates, "group"), collapse = " + "))
keep <- rowSums(y) >= minimum & rowSums(y) > 0
if (!any(keep) || any(colSums(y[keep, , drop = FALSE]) == 0)) {
  stop("No retained genes or an empty library after filtering. Check counts and min_total_count.")
}

suppressPackageStartupMessages({
  library(DESeq2)
  library(ggplot2)
})
# Cairo embeds Unicode glyphs for sample and group names in PDF output.
pdf_device <- if (capabilities("cairo")) cairo_pdf else pdf
message("DESeq2 ", packageVersion("DESeq2"), ". Retained ", sum(keep), " of ", nrow(y), " genes.")
dds <- DESeqDataSetFromMatrix(y[keep, , drop = FALSE], metadata, design = formula)
dds <- DESeq(dds)
normalized <- sweep(y, 2, sizeFactors(dds), "/")
write_tsv(data.frame(gene_id = genes, normalized, check.names = FALSE),
          file.path(outdir, "normalized_counts.tsv"))

summaries <- list()
intersection <- NULL
for (i in seq_len(nrow(comparisons))) {
  contrast <- comparisons[i, ]
  path <- if (nrow(comparisons) == 1L) outdir else file.path(outdir, contrast$name)
  dir.create(path, recursive = TRUE, showWarnings = FALSE)
  res <- results(dds, contrast = c("group", group_code(contrast$numerator),
                                   group_code(contrast$denominator)), alpha = alpha)
  # Reindex by gene ID. Keep NA for both untested and independently filtered statistics.
  tab <- as.data.frame(res)[match(genes, rownames(res)), , drop = FALSE]
  direction <- rep(NA_character_, length(genes))
  valid <- is.finite(tab$padj) & is.finite(tab$log2FoldChange)
  significant <- valid & tab$padj < alpha & abs(tab$log2FoldChange) >= lfc
  direction[valid] <- "ns"
  direction[significant & tab$log2FoldChange > 0] <- "up"
  direction[significant & tab$log2FoldChange < 0] <- "down"
  summaries[[i]] <- data.frame(contrast, n_numerator = sum(design$group == contrast$numerator),
      n_denominator = sum(design$group == contrast$denominator), genes = length(genes),
      retained = sum(keep), with_padj = sum(valid), alpha = alpha, min_abs_log2fc = lfc,
      min_total_count = minimum, up = sum(direction == "up", na.rm = TRUE),
      down = sum(direction == "down", na.rm = TRUE))
  if (shared) {
    calls <- ifelse(direction %in% c("up", "down"), direction, "")
    if (i == 1L) intersection <- calls else intersection[intersection != calls] <- ""
  }
  full <- data.frame(gene_id = genes, tab, Significance = direction, row.names = NULL)
  # Preserve round-trip precision for subsequent threshold checks.
  for (field in c("log2FoldChange", "padj")) {
    full[[field]] <- sprintf("%.17g", full[[field]])
  }
  write_tsv(full, file.path(path, "deseq2_result.xls"))

  title <- paste(contrast$numerator, "vs", contrast$denominator)
  pdf_device(file.path(path, "MA_plot.pdf"), width = 8, height = 6)
  plotMA(res, main = title, alpha = alpha)
  dev.off()
  volcano <- data.frame(fc = tab$log2FoldChange[valid],
      score = -log10(pmax(tab$padj[valid], .Machine$double.xmin)), direction = direction[valid])
  p <- ggplot(volcano, aes(fc, score, color = direction)) +
    geom_point(alpha = 0.65, size = 1.2) +
    scale_color_manual(values = c(down = "#28699e", ns = "#a5acb3", up = "#c7412a")) +
    geom_vline(xintercept = c(-lfc, lfc), linetype = "dashed") +
    geom_hline(yintercept = -log10(alpha), linetype = "dashed") +
    labs(title = title, x = "log2 fold change", y = "-log10 adjusted p-value") + theme_bw()
  ggsave(file.path(path, "volcano_plot.pdf"), p, device = pdf_device, width = 8, height = 6)
}
summary_table <- do.call(rbind, summaries)
print(summary_table)
write_tsv(summary_table, file.path(outdir, "summary.tsv"))
if (shared) {
  shared_rows <- nzchar(intersection)
  write_tsv(data.frame(gene_id = genes[shared_rows], direction = intersection[shared_rows]),
            file.path(outdir, "shared_changes.tsv"))
}

# VST without fixed subsampling also works when fewer than 1,000 genes pass the filter.
vsd <- varianceStabilizingTransformation(dds, blind = FALSE)
corr <- cor(assay(vsd))
if (any(!is.finite(corr))) stop("Sample correlations undefined. Check library quality and gene variation.")
write_tsv(data.frame(sample = colnames(y), corr, check.names = FALSE),
          file.path(outdir, "sample_correlations.tsv"))
size <- max(7, min(28, ncol(y) * 0.55))
cells <- data.frame(x = as.vector(col(corr)), y = as.vector(row(corr)), value = as.vector(corr))
p <- ggplot(cells, aes(x, y, fill = value)) + geom_tile() +
  scale_fill_gradient(low = "#f1f5fa", high = "#347ca0", name = "Pearson r") +
  scale_x_continuous(breaks = seq_len(ncol(y)), labels = colnames(y)) +
  scale_y_reverse(breaks = seq_len(ncol(y)), labels = colnames(y)) +
  coord_equal() + labs(title = "Sample correlations on VST expression", x = NULL, y = NULL) +
  theme_minimal() + theme(panel.grid = element_blank(), axis.text.x = element_text(angle = 45, hjust = 1))
if (ncol(y) <= 20) p <- p + geom_text(aes(label = sprintf("%.3f", value)), size = 3)
ggsave(file.path(outdir, "sample_similarity.pdf"), p, device = pdf_device, width = size + 1, height = size)

pca <- plotPCA(vsd, intgroup = "group", returnData = TRUE)
variance <- 100 * attr(pca, "percentVar")
pca$group <- design$group[match(pca$name, design$sample)]
p <- ggplot(pca, aes(PC1, PC2, color = group)) + geom_point(size = 3) +
  labs(title = "PCA on VST expression", x = sprintf("PC1 (%.1f%%)", variance[1]),
       y = sprintf("PC2 (%.1f%%)", variance[2])) + theme_bw()
ggsave(file.path(outdir, "pca_plot.pdf"), p, device = pdf_device, width = 8, height = 6)
