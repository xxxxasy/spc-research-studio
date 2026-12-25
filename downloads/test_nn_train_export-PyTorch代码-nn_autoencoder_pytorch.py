"""SPC 监控用神经网络（PyTorch 版），由 SPC 科研控制台的“神经网络结构”编辑器生成。

任务：自编码器（重构最近 WINDOW 个时刻）。输入 x 的形状 (batch, WINDOW, P)，已用第一阶段的均值、标准差标准化。
参数个数：428（与控制台里的 numpy 实现相同）。
监控统计量：每个输出元素的平方误差除以第一阶段的平均平方误差 v，再对元素取平均（在控时约为 1）；
控制限 h 按目标 ARL0 校准（控制台里可直接完成，或用这里的 statistic() 在模拟的在控序列上二分）。
注意：torch 的 Adam(weight_decay) 对全部参数加 L2，控制台的实现只对权重矩阵加，结果会略有不同。
结构 JSON：{"version": 1, "task": "autoencoder", "window": 8, "layers": [{"id": "L1", "type": "flatten"}, {"id": "L2", "type": "dense", "units": 16}, {"id": "L3", "type": "activation", "fn": "tanh"}, {"id": "L4", "type": "dense", "units": 4}, {"id": "L5", "type": "activation", "fn": "tanh"}, {"id": "L6", "type": "dense", "units": 16}, {"id": "L7", "type": "activation", "fn": "tanh"}], "residuals": []}
"""
import torch
import torch.nn as nn
import torch.nn.functional as F

WINDOW, P = 8, 1
TASK = "autoencoder"


class SPCNet(nn.Module):
    def __init__(self):
        super().__init__()
        self.l_L2 = nn.Linear(8, 16)
        self.l_L4 = nn.Linear(16, 4)
        self.l_L6 = nn.Linear(4, 16)
        self.head = nn.Linear(16, 8)   # 输出层

    def forward(self, x):
        o_input = x
        h = x
        h = h.flatten(1)
        h = self.l_L2(h)
        h = torch.tanh(h)
        h = self.l_L4(h)
        h = torch.tanh(h)
        h = self.l_L6(h)
        h = torch.tanh(h)
        return self.head(h.flatten(1) if h.dim() > 2 else h).view(-1, WINDOW, P)


def make_xy(z):
    """z: (m, P) 标准化的第一阶段序列 → (输入, 目标)。"""
    m = z.shape[0]
    if TASK == "autoencoder":
        x = torch.stack([z[t:t + WINDOW] for t in range(m - WINDOW + 1)])
        return x, x
    x = torch.stack([z[t:t + WINDOW] for t in range(m - WINDOW)])
    return x, z[WINDOW:]


def statistic(model, x, y, v):
    """监控统计量：mean(r² / v)；v 为第一阶段（训练集）上每个输出元素的平均平方误差。"""
    model.eval()
    with torch.no_grad():
        r = model(x) - y
    return (r * r / v).flatten(1).mean(dim=1)


def train(model, x, y, epochs=20, lr=0.003, batch=64, weight_decay=0.0001, patience=5, seed=1):
    """小批量 Adam，随机留 20% 验证，验证损失 patience 轮不降就停，取验证最好时的参数。"""
    torch.manual_seed(seed)
    n = x.shape[0]
    perm = torch.randperm(n)
    nv = int(round(0.2 * n)) if n >= 50 else 0
    va, tr = perm[:nv], perm[nv:]
    opt = torch.optim.Adam(model.parameters(), lr=lr, weight_decay=weight_decay)
    best, best_state, wait = float('inf'), None, 0
    for ep in range(epochs):
        model.train()
        order = tr[torch.randperm(tr.numel())]
        for s in range(0, order.numel(), batch):
            idx = order[s:s + batch]
            opt.zero_grad()
            loss = F.mse_loss(model(x[idx]), y[idx])
            loss.backward()
            opt.step()
        if nv:
            model.eval()
            with torch.no_grad():
                v = F.mse_loss(model(x[va]), y[va]).item()
            if v < best - 1e-9:
                best, best_state, wait = v, {k: t.clone() for k, t in model.state_dict().items()}, 0
            else:
                wait += 1
                if wait >= patience:
                    break
    if best_state is not None:
        model.load_state_dict(best_state)
    model.eval()
    with torch.no_grad():
        r = model(x) - y
    return (r * r).mean(dim=0).clamp_min(1e-8)   # v：每个输出元素的在控平均平方误差


if __name__ == "__main__":
    torch.manual_seed(0)
    z = torch.randn(600, P)
    x, y = make_xy(z)
    model = SPCNet()
    v = train(model, x, y)
    print(model)
    print('参数个数', sum(t.numel() for t in model.parameters()))
    print('在控统计量均值（约为 1）', statistic(model, x, y, v).mean().item())
