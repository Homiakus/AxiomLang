fn main() {
    let n: i64 = std::env::args().nth(1).unwrap().parse().unwrap();
    let table = [3_usize, 6, 4, 1, 5, 7, 2, 0];
    let mut index = 0;
    let mut sum = 0_i64;
    for _ in 0..n {
        index = table[index];
        sum += index as i64;
    }
    println!("{}", sum);
}
