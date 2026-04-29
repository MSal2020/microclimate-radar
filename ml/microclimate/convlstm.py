"""ConvLSTM nowcaster (PyTorch).

Encoder/forecaster architecture inspired by Shi et al., NeurIPS 2015.
This is a *stub* that runs but isn't trained yet — the layout & shapes
are correct, train.py only needs the dataset to be populated.

Input  : (B, T_in,  1, H, W)   T_in = 4 frames (last 20 min)
Output : (B, T_out, 1, H, W)   T_out = 12 frames (next 2h, 10-min cadence)
"""
from __future__ import annotations

try:
    import torch
    import torch.nn as nn
except ImportError:  # torch is optional outside the training image
    torch = None  # type: ignore[assignment]
    nn = None  # type: ignore[assignment]


if torch is not None:
    class ConvLSTMCell(nn.Module):
        def __init__(self, in_ch: int, hidden_ch: int, kernel_size: int = 3):
            super().__init__()
            pad = kernel_size // 2
            self.hidden_ch = hidden_ch
            self.conv = nn.Conv2d(in_ch + hidden_ch, 4 * hidden_ch, kernel_size, padding=pad)

        def forward(self, x, state):
            h, c = state
            gates = self.conv(torch.cat([x, h], dim=1))
            i, f, g, o = gates.chunk(4, dim=1)
            i, f, o = torch.sigmoid(i), torch.sigmoid(f), torch.sigmoid(o)
            g = torch.tanh(g)
            c_next = f * c + i * g
            h_next = o * torch.tanh(c_next)
            return h_next, c_next

        def init_state(self, batch: int, height: int, width: int, device):
            return (
                torch.zeros(batch, self.hidden_ch, height, width, device=device),
                torch.zeros(batch, self.hidden_ch, height, width, device=device),
            )


    class ConvLSTM(nn.Module):
        """Encoder + forecaster ConvLSTM.

        - Encoder reads input frames into a hidden state.
        - Forecaster decodes T_out future frames autoregressively.
        """

        def __init__(self, hidden_ch: int = 32, t_out: int = 12):
            super().__init__()
            self.t_out = t_out
            self.encoder = ConvLSTMCell(in_ch=1, hidden_ch=hidden_ch)
            self.forecaster = ConvLSTMCell(in_ch=1, hidden_ch=hidden_ch)
            self.head = nn.Conv2d(hidden_ch, 1, kernel_size=1)

        def forward(self, x):
            # x: (B, T_in, 1, H, W)
            b, t_in, _, h, w = x.shape
            device = x.device

            # Encode
            enc_state = self.encoder.init_state(b, h, w, device)
            for t in range(t_in):
                enc_state = self.encoder(x[:, t], enc_state)

            # Forecast — feed the last observed frame as prime, then own outputs.
            fc_state = enc_state
            last = x[:, -1]
            outputs = []
            for _ in range(self.t_out):
                fc_state = self.forecaster(last, fc_state)
                y = self.head(fc_state[0])
                # ReLU since rainfall ≥ 0.
                y = torch.relu(y)
                outputs.append(y)
                last = y
            return torch.stack(outputs, dim=1)  # (B, T_out, 1, H, W)
else:
    # Lightweight stand-ins so the module imports even without torch.
    class ConvLSTMCell:  # type: ignore[no-redef]
        pass

    class ConvLSTM:  # type: ignore[no-redef]
        pass
