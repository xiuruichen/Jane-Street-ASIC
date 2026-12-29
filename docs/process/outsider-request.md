# Would you pick a protocol for our chip?

We designed a small chip that learns wire protocols (the rules two chips use to talk over a few pins) as programs. The design is now frozen and [sealed](https://github.com/xiuruichen/Jane-Street-ASIC/releases/tag/rtl-freeze). To show that it can learn a protocol that we did not plan for, we need someone outside the team to choose one. **It takes about 15 minutes of your time, spread over two short sittings.** You need no chip knowledge, only a GitHub account and Python 3.

## What makes a good pick

- Any protocol with digital signals on up to 16 pins, each pin changing at most about 10 million times per second.
- It has a public description that both of us can read.
- It is not in [our list](../protocols.md).

Obscure is good. So is hard. Please do not tell us or anyone on the team what you are considering, and do not ask us whether it would work.

## First sitting: lock in your pick (10 minutes)

1. Download one small file, [`commit_pick.py`](../../scripts/challenge/commit_pick.py). It uses only Python itself and sends nothing anywhere.
2. Run it with your pick, and a link to the description:

   ```
   python commit_pick.py --pick "Name of the protocol, https://link-to-its-description"
   ```

3. It prints a line of 64 characters. Post that line as a comment on [this GitHub issue](https://github.com/xiuruichen/Jane-Street-ASIC/issues/6), by January 7, 2027. It proves later that you did not change your mind, and it tells us nothing about the pick.
4. Keep the file `reveal.json` that it wrote. Do not send it yet.

## Second sitting: reveal it (5 minutes)

When we reply to your comment, post the contents of `reveal.json` on the same issue. Our clock starts at that moment.

## What happens then

We write a program for the frozen chip, and check it against a tool or a reference that we did not write where one exists. All of it is public, commit by commit. We publish the time it took, everything that went wrong, and the result **even if we fail**. You may be named or stay anonymous, as you like.

The exact rules, and how anyone can check that the chip did not change, are in [outsider-challenge.md](outsider-challenge.md).
