fn fib(n: i64) -> i64 {
    if n < 2 { return n; }
    fib(n - 1) + fib(n - 2)
}
fn main() {
    println!("{}", fib(std::env::args().nth(1).unwrap().parse().unwrap()));
}
