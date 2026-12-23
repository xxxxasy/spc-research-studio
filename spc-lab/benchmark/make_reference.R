# 用 R 包 spc 的数值解（积分方程/马尔可夫链）生成只读基准 ARL 表。
# 用法：Rscript benchmark/make_reference.R > benchmark/reference_arl.json
# 约定：独立 N(0,1)，零状态，双侧；EWMA 为固定（稳态）控制限 c*sqrt(l/(2-l))，z0=0；
#       CUSUM 为两个单侧 CUSUM 组合，任一超过 h 报警。
suppressPackageStartupMessages(library(spc))

mus <- c(0, 0.25, 0.5, 1, 1.5, 2, 3)
num <- function(x) formatC(x, digits = 10, format = "g")
rows <- character(0)
add <- function(chart, params, h, mu, arl, fn) {
  p <- paste(sprintf('"%s": %s', names(params), sapply(params, num)), collapse = ", ")
  rows <<- c(rows, sprintf('    {"chart": "%s", "params": {%s}, "h": %s, "mu": %s, "arl": %s, "source": "%s"}',
                           chart, p, num(h), num(mu), num(arl), fn))
}

for (cfg in list(list(l = 0.1, c = 2.814), list(l = 0.2, c = 2.86), list(l = 0.05, c = 2.615))) {
  for (mu in mus) add("ewma", list(lam = cfg$l), cfg$c, mu,
                      xewma.arl(cfg$l, cfg$c, mu, sided = "two"), "spc::xewma.arl(sided='two', limits='fix')")
}
for (cfg in list(list(k = 0.5, h = 4), list(k = 0.5, h = 5), list(k = 0.25, h = 8))) {
  for (mu in mus) add("cusum", list(k = cfg$k), cfg$h, mu,
                      xcusum.arl(cfg$k, cfg$h, mu, sided = "two"), "spc::xcusum.arl(sided='two')")
}

crit <- character(0)
for (L0 in c(200, 370, 500)) {
  for (l in c(0.05, 0.1, 0.2)) crit <- c(crit, sprintf('    {"chart": "ewma", "params": {"lam": %s}, "target_arl0": %s, "h": %s, "source": "spc::xewma.crit(sided=\'two\')"}',
                                                        num(l), L0, num(xewma.crit(l, L0, sided = "two"))))
  for (k in c(0.25, 0.5)) crit <- c(crit, sprintf('    {"chart": "cusum", "params": {"k": %s}, "target_arl0": %s, "h": %s, "source": "spc::xcusum.crit(sided=\'two\')"}',
                                                    num(k), L0, num(xcusum.crit(k, L0, sided = "two"))))
}

cat("{\n")
cat(sprintf('  "schema": "spc-lab-reference/1",\n  "generated_by": "R %s, spc %s",\n',
            paste(R.version$major, R.version$minor, sep = "."), as.character(packageVersion("spc"))))
cat('  "conventions": "iid N(0,1), zero-state, two-sided; EWMA fixed limits c*sqrt(l/(2-l)), z0=0; alarm when statistic > h",\n')
cat('  "arl": [\n', paste(rows, collapse = ",\n"), '\n  ],\n', sep = "")
cat('  "critical_values": [\n', paste(crit, collapse = ",\n"), '\n  ]\n}\n', sep = "")
