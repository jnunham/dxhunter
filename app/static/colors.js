const colors = {
  "160m": "#9b7bff",
  "80m": "#5b8cff",
  "60m": "#3fb8ff",
  "40m": "#24d4c4",
  "30m": "#3ddc84",
  "20m": "#a9e34b",
  "17m": "#ffd43b",
  "15m": "#ffa94d",
  "12m": "#ff6b6b",
  "10m": "#f06595",
  "6m": "#da77f2",
  "2m": "#ced4da",
};
export const bandColor = band => colors[band] || '#ced4da';
