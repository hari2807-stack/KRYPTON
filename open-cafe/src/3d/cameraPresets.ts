import type { CameraPose, EnvironmentMood, SceneSection, WorldState } from '../types'

export const CAMERA_PRESETS: Record<SceneSection, CameraPose> = {
  home: { position: [0.15, 1.68, 7.4], target: [0, 1.32, -1.6], fov: 42 },
  menu: { position: [0.05, 1.52, -0.8], target: [0.2, 1.22, -6.1], fov: 38 },
  offers: { position: [3.9, 1.62, 1.35], target: [6.4, 1.48, -1.4], fov: 40 },
  about: { position: [-3.55, 1.72, 1.9], target: [-6.15, 1.45, -1.2], fov: 40 },
  contact: { position: [0.1, 1.7, 5.4], target: [0.15, 1.42, 8.6], fov: 40 },
  admin: { position: [0.2, 2.55, 4.6], target: [0, 1.35, -3.2], fov: 44 },
  'admin-menu': { position: [1.6, 2.15, 0.4], target: [0.4, 1.2, -5.6], fov: 40 },
  'admin-categories': { position: [-1.4, 2.2, 0.2], target: [-0.2, 1.25, -5.2], fov: 40 },
  'admin-offers': { position: [4.1, 2.05, 0.8], target: [6.2, 1.45, -1.1], fov: 40 },
  'admin-orders': { position: [0.3, 2.35, 2.4], target: [0, 1.1, -2.4], fov: 38 },
  'admin-reviews': { position: [-3.2, 2.1, 1.2], target: [-5.4, 1.4, -0.6], fov: 40 },
  'admin-restaurant': { position: [-2.4, 2.3, 3.6], target: [-4.8, 1.5, 1.2], fov: 42 },
  'admin-media': { position: [2.8, 2.2, 2.8], target: [4.6, 1.5, 0.4], fov: 42 },
  'admin-settings': { position: [0, 2.7, 6.2], target: [0, 1.6, 2.2], fov: 46 },
}

export const WORLD_FOR_SECTION: Record<SceneSection, WorldState> = {
  home: 'HOME_WORLD',
  menu: 'MENU_WORLD',
  offers: 'OFFERS_WORLD',
  about: 'ABOUT_WORLD',
  contact: 'CONTACT_WORLD',
  admin: 'ADMIN_WORLD',
  'admin-menu': 'ADMIN_WORLD',
  'admin-categories': 'ADMIN_WORLD',
  'admin-offers': 'ADMIN_WORLD',
  'admin-orders': 'ADMIN_WORLD',
  'admin-reviews': 'ADMIN_WORLD',
  'admin-restaurant': 'ADMIN_WORLD',
  'admin-media': 'ADMIN_WORLD',
  'admin-settings': 'ADMIN_WORLD',
}

export const ENVIRONMENT_MOODS: Record<WorldState, EnvironmentMood> = {
  HOME_WORLD: {
    ambient: 0.42,
    warmth: 1,
    windowGain: 1.15,
    accent: '#e8c48a',
    focus: [0, 1.4, 2],
  },
  MENU_WORLD: {
    ambient: 0.5,
    warmth: 1.12,
    windowGain: 0.85,
    accent: '#f0d4a8',
    focus: [0, 1.3, -5.5],
  },
  OFFERS_WORLD: {
    ambient: 0.46,
    warmth: 0.92,
    windowGain: 1.05,
    accent: '#d4b07a',
    focus: [6, 1.5, -1],
  },
  ABOUT_WORLD: {
    ambient: 0.4,
    warmth: 0.95,
    windowGain: 1.2,
    accent: '#cbb48a',
    focus: [-5.5, 1.5, -1],
  },
  CONTACT_WORLD: {
    ambient: 0.38,
    warmth: 0.88,
    windowGain: 1.35,
    accent: '#f2e1c4',
    focus: [0, 1.6, 8],
  },
  ADMIN_WORLD: {
    ambient: 0.48,
    warmth: 0.78,
    windowGain: 0.95,
    accent: '#c9a86c',
    focus: [0, 1.6, -2],
  },
}

export const ROUTE_TO_SECTION: Record<string, SceneSection> = {
  '/': 'home',
  '/menu': 'menu',
  '/offers': 'offers',
  '/about': 'about',
  '/contact': 'contact',
  '/admin/dashboard': 'admin',
  '/admin/menu': 'admin-menu',
  '/admin/categories': 'admin-categories',
  '/admin/offers': 'admin-offers',
  '/admin/orders': 'admin-orders',
  '/admin/reviews': 'admin-reviews',
  '/admin/restaurant': 'admin-restaurant',
  '/admin/media': 'admin-media',
  '/admin/settings': 'admin-settings',
}
