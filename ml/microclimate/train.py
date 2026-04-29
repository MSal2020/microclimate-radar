"""Training entrypoint for the ConvLSTM nowcaster.

Run on Azure ML or any GPU box with PyTorch installed:

    python -m microclimate.train \
        --db postgresql://... \
        --epochs 30 --batch-size 8 --lr 1e-3 \
        --out checkpoints/convlstm_v1.pt
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", required=True, help="Sync Postgres URL")
    parser.add_argument("--start", default=None, help="ISO timestamp; defaults to 14d ago")
    parser.add_argument("--end", default=None, help="ISO timestamp; defaults to now")
    parser.add_argument("--epochs", type=int, default=30)
    parser.add_argument("--batch-size", type=int, default=8)
    parser.add_argument("--lr", type=float, default=1e-3)
    parser.add_argument("--out", required=True, help="Checkpoint path")
    args = parser.parse_args()

    # Imports here so the module loads even if torch isn't installed.
    import psycopg
    import torch
    from torch.utils.data import DataLoader, Dataset

    from .convlstm import ConvLSTM
    from .dataset import SeqSpec, build_sequence, make_grid_fetcher

    end = datetime.fromisoformat(args.end) if args.end else datetime.now(timezone.utc)
    start = datetime.fromisoformat(args.start) if args.start else end - timedelta(days=14)
    print(f"Training window: {start.isoformat()} → {end.isoformat()}")

    conn = psycopg.connect(args.db)
    fetcher = make_grid_fetcher(conn)
    seq = SeqSpec()

    # Generate candidate end-times every 30 min.
    candidates: list[datetime] = []
    cursor = start + timedelta(minutes=seq.in_step_min * seq.t_in)
    while cursor + timedelta(minutes=seq.out_step_min * seq.t_out) <= end:
        candidates.append(cursor)
        cursor += timedelta(minutes=30)
    print(f"Candidate sequences: {len(candidates)}")

    class RainSeqDataset(Dataset):
        def __init__(self, ends: list[datetime]):
            self.ends = ends

        def __len__(self) -> int:
            return len(self.ends)

        def __getitem__(self, idx: int):
            ex = build_sequence(fetcher, self.ends[idx], seq)
            if ex is None:
                # Skip — DataLoader will collate; we just retry next index.
                return self.__getitem__((idx + 1) % len(self.ends))
            X, Y = ex
            return torch.from_numpy(X)[:, None], torch.from_numpy(Y)[:, None]

    ds = RainSeqDataset(candidates)
    dl = DataLoader(ds, batch_size=args.batch_size, shuffle=True, num_workers=2)

    device = "cuda" if torch.cuda.is_available() else "cpu"
    model = ConvLSTM(hidden_ch=32, t_out=seq.t_out).to(device)
    opt = torch.optim.Adam(model.parameters(), lr=args.lr)
    loss_fn = torch.nn.SmoothL1Loss()

    for epoch in range(args.epochs):
        model.train()
        total = 0.0
        n = 0
        for X, Y in dl:
            X, Y = X.to(device), Y.to(device)
            pred = model(X)
            loss = loss_fn(pred, Y)
            opt.zero_grad()
            loss.backward()
            opt.step()
            total += loss.item() * X.size(0)
            n += X.size(0)
        print(f"epoch {epoch + 1}/{args.epochs}  loss={total / max(1, n):.4f}")

    torch.save({"state_dict": model.state_dict(), "spec": vars(seq)}, args.out)
    print(f"Saved {args.out}")


if __name__ == "__main__":
    main()
