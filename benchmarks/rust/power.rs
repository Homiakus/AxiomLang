fn main() {
    let n: i64 = std::env::args().nth(1).unwrap().parse().unwrap();
    let mut x = -17_i64;
    for i in 0..n {
        x = (i - x * 7) / 8;
    }
    println!("{}", x);
}
