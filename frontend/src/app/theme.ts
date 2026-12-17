export const themes = [
  {id:'white', name:'江南白墙', color:'#efeee8'},
  {id:'pink', name:'柿子粉', color:'#faae97'},
  {id:'celadon', name:'天青色', color:'#bbdcdc'},
] as const;

export type Theme = typeof themes[number];

const storageKey = 'kaki:theme';

export function readTheme(): Theme {
  try {
    const saved = localStorage.getItem(storageKey);
    return themes.find(theme => theme.id === saved) ?? themes[0];
  } catch {
    return themes[0];
  }
}

export function saveTheme(theme: Theme) {
  try {
    localStorage.setItem(storageKey, theme.id);
    return true;
  } catch {
    return false;
  }
}
