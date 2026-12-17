import '@testing-library/jest-dom/vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import FirmwarePage from '../src/pages/FirmwarePage';
import { browseFirmware } from '../src/api/client';

vi.mock('../src/api/client', () => ({ browseFirmware: vi.fn() }));

it('opens a project and source, pages through lines and returns via breadcrumbs', async () => {
  vi.mocked(browseFirmware).mockImplementation(async path => {
    if (path === 'px4/main.cpp') return { source: 'first\n'.repeat(1000) + 'last' };
    if (path === 'px4') return { entries: [{ name: 'main.cpp', size: 6004 }] };
    return { entries: [{ name: 'px4', size: null }] };
  });
  render(<FirmwarePage />);
  fireEvent.click(await screen.findByText('px4'));
  fireEvent.click(await screen.findByText('main.cpp'));
  fireEvent.click(await screen.findByText('下一页'));
  expect(screen.getByText('last')).toHaveTextContent('1001last');
  fireEvent.click(screen.getByRole('button', { name: 'px4' }));
  expect(await screen.findByText('上级目录')).toBeVisible();
});
