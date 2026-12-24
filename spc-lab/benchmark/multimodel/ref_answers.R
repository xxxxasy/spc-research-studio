# 多模型对比任务集的参考答案：全部由 R（spc、qcc、MSQC、stats）独立算出，不用控制台的数字。
# 用法：Rscript ref_answers.R > ../reference_answers.json
suppressPackageStartupMessages({library(spc); library(qcc); library(MSQC)})
o <- list()
o$T01 <- list(arl0 = 1/(2*pnorm(-3)), arl1_d1 = 1/(pnorm(-3-1) + pnorm(-3+1)))
o$T02 <- list(arl0 = xewma.arl(0.1, 2.814, 0, sided="two"), arl1_d0.5 = xewma.arl(0.1, 2.814, 0.5, sided="two"),
              arl1_d1 = xewma.arl(0.1, 2.814, 1, sided="two"))
o$T03 <- list(L = xewma.crit(0.1, 370, sided="two"))
o$T04 <- list(arl0 = xcusum.arl(0.5, 4, 0, sided="two"), arl0_fir = xcusum.arl(0.5, 4, 0, hs=2, sided="two"))
o$T05 <- list(h = xcusum.crit(0.5, 370, sided="two"))
o$T06 <- list(arl0_we = 91.75)   # Champ & Woodall (1987)，规则 1、2、5、6，spc 文档重印
data(pistonrings)
g <- qcc.groups(pistonrings$diameter, pistonrings$sample)
q <- qcc(g[1:25,], type="xbar", newdata=g[26:40,], plot=FALSE)
o$T07 <- list(center = q$center, ucl = q$limits[1,2], lcl = q$limits[1,1], beyond = as.integer(q$violations$beyond.limits))
data(orangejuice)
oj <- with(orangejuice, qcc(D[trial], sizes=size[trial], type="p", plot=FALSE))
o$T08 <- list(center = oj$center, ucl = oj$limits[1,2], lcl = oj$limits[1,1], beyond = as.integer(oj$violations$beyond.limits))
data(circuit)
cc <- with(circuit, qcc(x[trial], sizes=size[trial], type="c", plot=FALSE))
o$T09 <- list(center = cc$center, ucl = cc$limits[1,2], lcl = cc$limits[1,1], beyond = as.integer(cc$violations$beyond.limits))
q1 <- qcc(g[1:25,], type="xbar", plot=FALSE); pdf(NULL)
pc <- process.capability(q1, spec.limits=c(73.95, 74.05), target=74, print=FALSE)
o$T11 <- list(Cp = unname(pc$indices["Cp", 1]), Cpk = unname(pc$indices["Cp_k", 1]))
data(bimetal1)
m <- mqcc(bimetal1, type="T2.single", confidence.level=1-0.0027, plot=FALSE)
o$T12 <- list(ucl = m$limits[1,2], beyond = as.integer(m$violations$beyond.limits))
o$T13 <- list(ucl_phase2 = 5*(28+1)*(28-1)/(28*(28-5)) * qf(1-0.0027, 5, 28-5))
o$T14 <- list(h = mewma.crit(0.1, 200, 2))
o$T15 <- list(arl1 = mewma.arl(0.1, mewma.crit(0.1, 200, 2), 2, delta=1))
tt <- t.test(extra ~ group, data=sleep)
o$T16 <- list(t = unname(tt$statistic), df = unname(tt$parameter), p = tt$p.value)
pt2 <- t.test(sleep$extra[sleep$group==1], sleep$extra[sleep$group==2], paired=TRUE)
o$T17 <- list(t = unname(pt2$statistic), df = unname(pt2$parameter), p = pt2$p.value)
a <- summary(aov(weight ~ group, data=PlantGrowth))[[1]]
o$T18 <- list(F = a$`F value`[1], p = a$`Pr(>F)`[1])
o$T19 <- list(q = qtukey(0.95, 3, 2000))
sw <- shapiro.test(pistonrings$diameter[1:125])
o$T20 <- list(W = unname(sw$statistic), p = sw$p.value)
o$T21 <- list(k = tol.lim.fac(20, 0.95, 0.05))   # 覆盖 95%、置信 95%（a = 1 − 置信水平）
o$T22 <- list(L = xewma.crit(0.05, 200, sided="two"),
              arl1_d0.5 = xewma.arl(0.05, xewma.crit(0.05, 200, sided="two"), 0.5, sided="two"))
e <- xewma.crit(0.1, 370, sided="two"); hc <- xcusum.crit(0.5, 370, sided="two")
o$T23 <- list(ewma_arl1 = xewma.arl(0.1, e, 0.5, sided="two"), cusum_arl1 = xcusum.arl(0.5, hc, 0.5, sided="two"),
              faster = ifelse(xewma.arl(0.1, e, 0.5, sided="two") < xcusum.arl(0.5, hc, 0.5, sided="two"), "EWMA", "CUSUM"))
vt <- var.test(len ~ supp, data=ToothGrowth)
o$T24 <- list(F = unname(vt$statistic), p = vt$p.value)
cat(jsonlite_like <- NULL)
toj <- function(x) { if (is.list(x)) { paste0("{", paste(sprintf('"%s": %s', names(x), sapply(x, toj)), collapse=", "), "}") }
  else if (is.character(x)) sprintf('"%s"', x) else if (length(x) == 0) "[]" else if (length(x) > 1 || is.integer(x)) paste0("[", paste(formatC(x, digits=12, format="g"), collapse=", "), "]")
  else formatC(x, digits=12, format="g") }
cat(toj(o), "\n")
