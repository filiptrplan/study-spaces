import { Button, Card, TextInput } from '@mantine/core';
import { useState } from 'react';
import { Link } from 'react-router';
import {
  clearDemoUserId,
  demoUserId,
  isUserId,
  randomUserId,
  setDemoUserId,
} from '../domain/demoUser';

/** Open the admin pages, or become another user (when `/me` says `demo`).
    Switching reloads the app so every query and the events stream use the new user. */
export function DemoCard({ userId }: { userId: string }) {
  const [value, setValue] = useState(userId);
  const valid = isUserId(value);
  const changed = value.trim().toLowerCase() !== userId.toLowerCase();

  const switched = demoUserId() !== undefined;

  function become(id?: string) {
    if (id) setDemoUserId(id);
    else clearDemoUserId();
    window.location.reload();
  }

  return (
    <Card component="section" aria-label="Demo settings">
      <div className="grid gap-3">
        <Button component={Link} to="/admin" variant="secondary">
          Go to admin
        </Button>
        <form
          className="grid gap-3"
          onSubmit={(event) => {
            event.preventDefault();
            if (valid && changed) become(value);
          }}
        >
          <TextInput
            label="User ID"
            name="user-id"
            autoComplete="off"
            spellCheck={false}
            value={value}
            error={value && !valid ? 'Enter a UUID' : undefined}
            onChange={(event) => setValue(event.currentTarget.value)}
            onFocus={(event) => event.currentTarget.select()}
          />
          <div className="flex gap-2">
            <Button
              type="submit"
              variant="secondary"
              className="flex-1"
              disabled={!valid || !changed}
            >
              Set user ID
            </Button>
            <Button
              variant="quiet"
              className="flex-1"
              onClick={() => become(randomUserId())}
            >
              New user
            </Button>
          </div>
          {switched && (
            <Button variant="quiet" onClick={() => become()}>
              Back to my account
            </Button>
          )}
        </form>
      </div>
    </Card>
  );
}
