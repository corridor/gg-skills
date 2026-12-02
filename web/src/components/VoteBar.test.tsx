import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { VoteBar } from "./VoteBar";

test("clicking Both bad calls onVote with bad", async () => {
  const onVote = vi.fn();
  render(<VoteBar onVote={onVote} disabled={false} />);
  expect(screen.getByText("Which is better?")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Both bad" }));
  expect(onVote).toHaveBeenCalledWith("bad");
});

test("buttons are disabled while a vote is in flight", async () => {
  const onVote = vi.fn();
  render(<VoteBar onVote={onVote} disabled />);
  for (const name of ["A is better", "Tie", "Both bad", "B is better"]) {
    expect(screen.getByRole("button", { name })).toBeDisabled();
  }
});
