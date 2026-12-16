// react-markdown 8's mapped props still use the pre-React 19 JSX name.
declare namespace JSX {
  type IntrinsicElements = import('react').JSX.IntrinsicElements;
}
