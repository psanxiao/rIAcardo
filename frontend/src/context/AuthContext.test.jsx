import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { AuthProvider, useAuth } from './AuthContext';

const { api } = vi.hoisted(() => ({
  api: { get: vi.fn(), post: vi.fn() },
}));

vi.mock('../services/api', () => ({ default: api }));

const Probe = () => {
  const { user, isLoading, login, logout } = useAuth();
  return (
    <div>
      <span data-testid="loading">{isLoading ? 'true' : 'false'}</span>
      <span data-testid="user">{user?.email || 'none'}</span>
      <button onClick={() => login('tok-1')}>login</button>
      <button onClick={logout}>logout</button>
    </div>
  );
};

const renderWithAuth = () =>
  render(
    <AuthProvider>
      <Probe />
    </AuthProvider>
  );

describe('AuthContext', () => {
  beforeEach(() => {
    vi.resetAllMocks();
    localStorage.clear();
    api.get.mockResolvedValue({ data: { email: 'x@y.dev', full_name: 'X' } });
  });

  it('starts logged out and loads without a token', async () => {
    renderWithAuth();
    expect(await screen.findByTestId('loading')).toHaveTextContent('false');
    expect(screen.getByTestId('user')).toHaveTextContent('none');
  });

  it('fetches the profile after login and clears it on logout', async () => {
    renderWithAuth();
    await screen.findByTestId('loading');

    fireEvent.click(screen.getByRole('button', { name: 'login' }));
    await waitFor(() => expect(screen.getByTestId('user')).toHaveTextContent('x@y.dev'));
    expect(api.get).toHaveBeenCalledWith('/api/auth/profile');
    expect(localStorage.getItem('token')).toBe('tok-1');

    fireEvent.click(screen.getByRole('button', { name: 'logout' }));
    await waitFor(() => expect(screen.getByTestId('user')).toHaveTextContent('none'));
    expect(localStorage.getItem('token')).toBeNull();
  });

  it('silently refreshes an aging JWT without refetching profile in a loop', async () => {
    const exp = Math.floor(Date.now() / 1000) + 10 * 24 * 60 * 60; // 10 days left (< 29d threshold)
    const agingJwt = `hdr.${btoa(JSON.stringify({ sub: 'u1', exp }))}.sig`;
    localStorage.setItem('token', agingJwt);
    api.post.mockResolvedValue({ data: { access_token: 'fresh-jwt-token' } });

    renderWithAuth();

    await waitFor(() => expect(screen.getByTestId('user')).toHaveTextContent('x@y.dev'));
    await waitFor(() => expect(api.post).toHaveBeenCalledWith('/api/auth/refresh'));
    await waitFor(() => expect(localStorage.getItem('token')).toBe('fresh-jwt-token'));
    expect(api.get).toHaveBeenCalledTimes(1);
  });
});